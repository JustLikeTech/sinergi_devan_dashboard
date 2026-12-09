"""Tiled RGB -> NDVI inference with feathered blending (Pix2Pix and CycleGAN generators)."""

from __future__ import annotations

import logging
from collections.abc import Callable
from pathlib import Path
from typing import Protocol

import numpy as np
import torch
import torch.nn as nn
from scipy.ndimage import gaussian_filter

from app.config import BACKEND_DIR, get_settings
from app.models.analysis import ModelVersion

logger = logging.getLogger(__name__)

BATCH_SIZE = 8


class PipelineError(Exception):
    """Pipeline failure; `code` is looked up in MESSAGES (pipeline.py, M3.4)."""

    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


class NdviGenerator(Protocol):
    def predict_tile(self, batch: np.ndarray) -> np.ndarray:
        """(N,3,T,T) float32 in [-1,1] -> (N,T,T)."""


class _UNetGenerator(nn.Module):
    """8-level U-Net: RGB (3 ch) -> NDVI (1 ch), input 256x256.
    BatchNorm. Matches orthomosaic training checkpoint layout (e1/e2.../bot/d1.../out)."""

    @staticmethod
    def _enc(in_c: int, out_c: int) -> nn.Sequential:
        return nn.Sequential(
            nn.LeakyReLU(0.2, True),
            nn.Conv2d(in_c, out_c, 4, 2, 1, bias=False),
            nn.BatchNorm2d(out_c),
        )

    @staticmethod
    def _dec(in_c: int, out_c: int, dropout: bool = False) -> nn.Sequential:
        layers: list = [
            nn.ReLU(True),
            nn.ConvTranspose2d(in_c, out_c, 4, 2, 1, bias=False),
            nn.BatchNorm2d(out_c),
        ]
        if dropout:
            layers.append(nn.Dropout(0.5))
        return nn.Sequential(*layers)

    def __init__(self, in_nc: int = 3, out_nc: int = 1, ngf: int = 64):
        super().__init__()
        # Encoder (no act/BN on first layer)
        self.e1  = nn.Conv2d(in_nc, ngf, 4, 2, 1, bias=False)
        self.e2  = self._enc(ngf,     ngf * 2)
        self.e3  = self._enc(ngf * 2, ngf * 4)
        self.e4  = self._enc(ngf * 4, ngf * 8)
        self.e5  = self._enc(ngf * 8, ngf * 8)
        self.e6  = self._enc(ngf * 8, ngf * 8)
        self.e7  = self._enc(ngf * 8, ngf * 8)
        # Bottleneck (no BN)
        self.bot = nn.Sequential(
            nn.LeakyReLU(0.2, True),
            nn.Conv2d(ngf * 8, ngf * 8, 4, 2, 1, bias=False),
        )
        # Decoder (skip-cat before each block)
        self.d7  = self._dec(ngf * 8,  ngf * 8, dropout=True)
        self.d6  = self._dec(ngf * 16, ngf * 8, dropout=True)
        self.d5  = self._dec(ngf * 16, ngf * 8, dropout=True)
        self.d4  = self._dec(ngf * 16, ngf * 8)
        self.d3  = self._dec(ngf * 16, ngf * 4)
        self.d2  = self._dec(ngf * 8,  ngf * 2)
        self.d1  = self._dec(ngf * 4,  ngf)
        self.out = nn.Sequential(
            nn.ReLU(True),
            nn.ConvTranspose2d(ngf * 2, out_nc, 4, 2, 1),
            nn.Tanh(),
        )

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        e1 = self.e1(x)
        e2 = self.e2(e1)
        e3 = self.e3(e2)
        e4 = self.e4(e3)
        e5 = self.e5(e4)
        e6 = self.e6(e5)
        e7 = self.e7(e6)
        b  = self.bot(e7)
        d  = self.d7(b)
        d  = self.d6(torch.cat([d, e7], 1))
        d  = self.d5(torch.cat([d, e6], 1))
        d  = self.d4(torch.cat([d, e5], 1))
        d  = self.d3(torch.cat([d, e4], 1))
        d  = self.d2(torch.cat([d, e3], 1))
        d  = self.d1(torch.cat([d, e2], 1))
        return self.out(torch.cat([d, e1], 1))


class _UNetGeneratorInstanceNorm(nn.Module):
    """8-level U-Net: RGB (3 ch) -> NDVI (1 ch), input 256x256.
    InstanceNorm(affine=False), Conv->Norm->Act ordering. Matches the
    best_G.pth checkpoint layout (d1..d8/u1..u7/final), a separately
    trained, more converged run than the e1../out (BatchNorm) checkpoint."""

    class _Block(nn.Module):
        """Wraps a Sequential as `.model` to match the checkpoint's
        `d1.model.0.weight`-style parameter names."""

        def __init__(self, *layers):
            super().__init__()
            self.model = nn.Sequential(*layers)

        def forward(self, x: torch.Tensor) -> torch.Tensor:
            return self.model(x)

    @classmethod
    def _down(cls, in_c: int, out_c: int, norm: bool = True) -> nn.Module:
        layers: list = [nn.Conv2d(in_c, out_c, 4, 2, 1, bias=not norm)]
        if norm:
            layers.append(nn.InstanceNorm2d(out_c, affine=False))
        layers.append(nn.LeakyReLU(0.2, True))
        return cls._Block(*layers)

    @classmethod
    def _up(cls, in_c: int, out_c: int, norm: bool = True) -> nn.Module:
        layers: list = [nn.ConvTranspose2d(in_c, out_c, 4, 2, 1, bias=not norm)]
        if norm:
            layers.append(nn.InstanceNorm2d(out_c, affine=False))
        layers.append(nn.ReLU(True))
        return cls._Block(*layers)

    def __init__(self, in_nc: int = 3, out_nc: int = 1, ngf: int = 64):
        super().__init__()
        self.d1 = self._down(in_nc,    ngf,     norm=False)
        self.d2 = self._down(ngf,      ngf * 2)
        self.d3 = self._down(ngf * 2,  ngf * 4)
        self.d4 = self._down(ngf * 4,  ngf * 8)
        self.d5 = self._down(ngf * 8,  ngf * 8)
        self.d6 = self._down(ngf * 8,  ngf * 8)
        self.d7 = self._down(ngf * 8,  ngf * 8)
        self.d8 = self._down(ngf * 8,  ngf * 8, norm=False)
        self.u1 = self._up(ngf * 8,  ngf * 8)
        self.u2 = self._up(ngf * 16, ngf * 8)
        self.u3 = self._up(ngf * 16, ngf * 8)
        self.u4 = self._up(ngf * 16, ngf * 8)
        self.u5 = self._up(ngf * 16, ngf * 4)
        self.u6 = self._up(ngf * 8,  ngf * 2)
        self.u7 = self._up(ngf * 4,  ngf)
        self.final = nn.Sequential(
            nn.ConvTranspose2d(ngf * 2, out_nc, 4, 2, 1),
            nn.Tanh(),
        )

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        d1 = self.d1(x)
        d2 = self.d2(d1)
        d3 = self.d3(d2)
        d4 = self.d4(d3)
        d5 = self.d5(d4)
        d6 = self.d6(d5)
        d7 = self.d7(d6)
        d8 = self.d8(d7)
        u1 = self.u1(d8)
        u2 = self.u2(torch.cat([u1, d7], 1))
        u3 = self.u3(torch.cat([u2, d6], 1))
        u4 = self.u4(torch.cat([u3, d5], 1))
        u5 = self.u5(torch.cat([u4, d4], 1))
        u6 = self.u6(torch.cat([u5, d3], 1))
        u7 = self.u7(torch.cat([u6, d2], 1))
        return self.final(torch.cat([u7, d1], 1))


class _ResnetBlock(nn.Module):
    """Single ResNet residual block with ReflectionPad + InstanceNorm."""

    def __init__(self, dim: int, use_bias: bool = True):
        super().__init__()
        self.conv_block = nn.Sequential(
            nn.ReflectionPad2d(1),
            nn.Conv2d(dim, dim, kernel_size=3, padding=0, bias=use_bias),
            nn.InstanceNorm2d(dim, affine=False, track_running_stats=False),
            nn.ReLU(True),
            nn.ReflectionPad2d(1),
            nn.Conv2d(dim, dim, kernel_size=3, padding=0, bias=use_bias),
            nn.InstanceNorm2d(dim, affine=False, track_running_stats=False),
        )

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        return x + self.conv_block(x)


class _ResnetGenerator(nn.Module):
    """ResNet-9 generator: RGB (3 ch) -> NDVI (1 ch), any spatial size >= 16.

    Architecture matches junyanz/pytorch-CycleGAN-and-pix2pix ResnetGenerator
    with InstanceNorm (affine=False), n_blocks=9, ngf=64, n_downsampling=2.
    State dict keys: model.1.weight (first conv) … model.26.weight (last conv).
    """

    def __init__(
        self,
        input_nc: int = 3,
        output_nc: int = 1,
        ngf: int = 64,
        n_blocks: int = 9,
        n_downsampling: int = 2,
    ):
        super().__init__()
        use_bias = True  # InstanceNorm -> always use bias

        layers: list = [
            nn.ReflectionPad2d(3),
            nn.Conv2d(input_nc, ngf, kernel_size=7, padding=0, bias=use_bias),
            nn.InstanceNorm2d(ngf, affine=False, track_running_stats=False),
            nn.ReLU(True),
        ]
        for i in range(n_downsampling):
            mult = 2 ** i
            layers += [
                nn.Conv2d(ngf * mult, ngf * mult * 2, kernel_size=3,
                          stride=2, padding=1, bias=use_bias),
                nn.InstanceNorm2d(ngf * mult * 2, affine=False, track_running_stats=False),
                nn.ReLU(True),
            ]
        mult = 2 ** n_downsampling
        for _ in range(n_blocks):
            layers.append(_ResnetBlock(ngf * mult, use_bias=use_bias))
        for i in range(n_downsampling):
            mult = 2 ** (n_downsampling - i)
            layers += [
                nn.ConvTranspose2d(ngf * mult, ngf * mult // 2, kernel_size=3,
                                   stride=2, padding=1, output_padding=1, bias=use_bias),
                nn.InstanceNorm2d(ngf * mult // 2, affine=False, track_running_stats=False),
                nn.ReLU(True),
            ]
        layers += [
            nn.ReflectionPad2d(3),
            nn.Conv2d(ngf, output_nc, kernel_size=7, padding=0),
            nn.Tanh(),
        ]
        self.model = nn.Sequential(*layers)

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        return self.model(x)


class _TorchGenerator:
    """Shared batch runner: both families take rgb/127.5-1 (already applied by predict_tiled)."""

    def __init__(self, net: nn.Module, smooth_sigma: float):
        self.net, self.smooth_sigma = net.eval(), smooth_sigma

    def predict_tile(self, batch: np.ndarray) -> np.ndarray:
        with torch.no_grad():
            out = self.net(torch.from_numpy(batch)).squeeze(1).numpy()
        if self.smooth_sigma > 0:
            out = np.stack([gaussian_filter(o, sigma=self.smooth_sigma) for o in out])
        return out.astype(np.float32)


def _load_pix2pix(path: Path) -> _TorchGenerator:
    ckpt = torch.load(path, map_location="cpu", weights_only=False)
    state = ckpt["G"] if isinstance(ckpt, dict) and "G" in ckpt else ckpt
    # Two incompatible checkpoint layouts exist (BatchNorm e1../out vs InstanceNorm d1../final).
    arch = _UNetGeneratorInstanceNorm if "d1.model.0.weight" in state else _UNetGenerator
    net = arch(in_nc=3, out_nc=1, ngf=64)
    net.load_state_dict(state)
    return _TorchGenerator(net, 2.0)


def _load_cyclegan(path: Path) -> _TorchGenerator:
    state = torch.load(path, map_location="cpu", weights_only=False)
    if any(k.startswith("module.") for k in state):  # DataParallel prefix
        state = {k[len("module."):]: v for k, v in state.items()}
    net = _ResnetGenerator(input_nc=3, output_nc=1, ngf=64, n_blocks=9)
    net.load_state_dict(state)
    return _TorchGenerator(net, 1.5)


_cache: dict[tuple, NdviGenerator] = {}
_override: NdviGenerator | None = None


def set_generator_override(gen: NdviGenerator | None) -> None:
    """Tests only: make load_generator return `gen`."""
    global _override
    _override = gen


def load_generator(model: ModelVersion) -> NdviGenerator:
    if _override is not None:
        return _override
    path = (BACKEND_DIR / model.checkpoint_path).resolve()  # absolute paths win over BACKEND_DIR
    if not path.is_file():
        raise PipelineError("model_missing")
    key = (model.name, model.checkpoint_sha256 or str(path), path.stat().st_mtime_ns)  # replaced file reloads
    if key not in _cache:
        torch.set_num_threads(get_settings().torch_threads)
        loader = _load_pix2pix if model.family == "pix2pix" else _load_cyclegan
        try:
            gen = loader(path)
        except Exception:
            logger.exception("checkpoint could not be loaded: %s (%s)", model.name, path.name)
            raise PipelineError("model_missing") from None
        for old in [k for k in _cache if k[0] == model.name]:  # drop the replaced checkpoint's weights
            del _cache[old]
        _cache[key] = gen
        logger.info("generator loaded: %s (%s)", model.name, path.name)
    return _cache[key]


def _positions(dim: int, tile: int, step: int) -> list[int]:
    pos = list(range(0, dim - tile + 1, step))
    if pos[-1] + tile < dim:
        pos.append(dim - tile)
    return pos


def _ramp(tile: int, overlap: int, at_start: bool, at_end: bool) -> np.ndarray:
    """1-D weights: linear rise over `overlap` px on tile edges that are not image edges."""
    w = np.ones(tile, np.float32)
    if overlap:
        up = (np.arange(overlap, dtype=np.float32) + 1) / (overlap + 1)
        if not at_start:
            w[:overlap] = up
        if not at_end:
            w[tile - overlap:] = np.minimum(w[tile - overlap:], up[::-1])
    return w


def predict_tiled(rgb: np.ndarray, gen: NdviGenerator, tile: int = 256, overlap: int = 32,
                  on_progress: Callable[[float], None] | None = None) -> np.ndarray:
    """rgb (H,W,3) uint8 -> (H,W) float32 NDVI in [-1,1]. Never resizes."""
    h, w = rgb.shape[:2]
    ph, pw = max(h, tile) - h, max(w, tile) - w
    if ph or pw:
        # reflect needs a dimension > 1 px; fall back to edge for 1-px images
        mode = "reflect" if min(h, w) > 1 else "edge"
        rgb = np.pad(rgb, ((0, ph), (0, pw), (0, 0)), mode=mode)
    H, W = rgb.shape[:2]
    step = max(tile - overlap, 1)
    ys, xs = _positions(H, tile, step), _positions(W, tile, step)
    coords = [(y, x) for y in ys for x in xs]
    acc = np.zeros((H, W), np.float32)
    wsum = np.zeros((H, W), np.float32)
    for i in range(0, len(coords), BATCH_SIZE):
        chunk = coords[i:i + BATCH_SIZE]
        batch = np.stack([rgb[y:y + tile, x:x + tile] for y, x in chunk])
        batch = np.ascontiguousarray(batch.transpose(0, 3, 1, 2), dtype=np.float32) / 127.5 - 1.0
        pred = gen.predict_tile(batch)
        for (y, x), p in zip(chunk, pred):
            wt = np.outer(_ramp(tile, overlap, y == 0, y + tile == H),
                          _ramp(tile, overlap, x == 0, x + tile == W))
            acc[y:y + tile, x:x + tile] += wt * p
            wsum[y:y + tile, x:x + tile] += wt
        if on_progress:
            on_progress(min(i + len(chunk), len(coords)) / len(coords))
    return np.clip(acc / wsum, -1.0, 1.0)[:h, :w].astype(np.float32)
