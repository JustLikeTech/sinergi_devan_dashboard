"""Pix2Pix RGB-to-NDVI inference engine."""

from __future__ import annotations

from pathlib import Path
from typing import Union

import numpy as np
import torch
import torch.nn as nn
from PIL import Image
from scipy.ndimage import gaussian_filter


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
    def _down(cls, in_c: int, out_c: int, norm: bool = True) -> "nn.Module":
        layers: list = [nn.Conv2d(in_c, out_c, 4, 2, 1, bias=not norm)]
        if norm:
            layers.append(nn.InstanceNorm2d(out_c, affine=False))
        layers.append(nn.LeakyReLU(0.2, True))
        return cls._Block(*layers)

    @classmethod
    def _up(cls, in_c: int, out_c: int, norm: bool = True) -> "nn.Module":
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


class Pix2PixNDVI:
    """Inference wrapper for the trained Pix2Pix RGB-to-NDVI model."""

    INPUT_SIZE = 256
    LOAD_SIZE = 512

    def __init__(
        self,
        checkpoint_path: Union[str, Path],
        device: str = "cpu",
        smooth_sigma: float = 2.0,
    ) -> None:
        self.device = torch.device(device)
        self.smooth_sigma = smooth_sigma
        ckpt = torch.load(checkpoint_path, map_location=self.device, weights_only=False)
        state = ckpt["G"] if isinstance(ckpt, dict) and "G" in ckpt else ckpt
        # Two incompatible checkpoints exist from separate training runs
        # (BatchNorm e1../out layout vs InstanceNorm d1../final layout) —
        # detect which one this state_dict matches instead of hardcoding.
        arch = _UNetGeneratorInstanceNorm if "d1.model.0.weight" in state else _UNetGenerator
        self._G = arch(in_nc=3, out_nc=1, ngf=64).to(self.device)
        self._G.load_state_dict(state)
        self._G.eval()
        n_params = sum(p.numel() for p in self._G.parameters())
        print(f"[Pix2PixNDVI] loaded {Path(checkpoint_path).name} ({n_params:,} params) on {device}")

    def _preprocess(self, img: Image.Image) -> torch.Tensor:
        """Resize -> CenterCrop(256) -> normalize to [-1, 1]."""
        img = img.convert("RGB")
        w, h = img.size
        scale = self.LOAD_SIZE / min(w, h)
        new_w, new_h = int(w * scale), int(h * scale)
        img = img.resize((new_w, new_h), Image.BICUBIC)
        left, top = (new_w - self.INPUT_SIZE) // 2, (new_h - self.INPUT_SIZE) // 2
        img = img.crop((left, top, left + self.INPUT_SIZE, top + self.INPUT_SIZE))
        arr = np.array(img, dtype=np.float32) / 127.5 - 1.0
        return torch.from_numpy(arr).permute(2, 0, 1).unsqueeze(0).to(self.device)

    def predict(self, pil_image: Image.Image) -> np.ndarray:
        """Predict a 256x256 synthetic NDVI map from an RGB image."""
        with torch.no_grad():
            pred = self._G(self._preprocess(pil_image)).cpu().squeeze().numpy()
        if self.smooth_sigma > 0:
            pred = gaussian_filter(pred, sigma=self.smooth_sigma)
        return pred.astype(np.float32)

    def predict_full_res(self, pil_image: Image.Image, overlap: int = 32) -> np.ndarray:
        """Predict NDVI at original resolution using blended 256x256 tiles."""
        if not 0 <= overlap < self.INPUT_SIZE:
            raise ValueError(f"overlap must be between 0 and {self.INPUT_SIZE - 1}")
        arr = np.array(pil_image.convert("RGB"), dtype=np.float32)
        h, w = arr.shape[:2]
        if h < self.INPUT_SIZE or w < self.INPUT_SIZE:
            return self.predict(pil_image)
        step = self.INPUT_SIZE - overlap
        acc = np.zeros((h, w), dtype=np.float32)
        count = np.zeros((h, w), dtype=np.float32)

        def tile_positions(dim: int) -> list[int]:
            positions = list(range(0, dim - self.INPUT_SIZE + 1, step))
            if not positions or positions[-1] + self.INPUT_SIZE < dim:
                positions.append(max(0, dim - self.INPUT_SIZE))
            return positions

        for y in tile_positions(h):
            for x in tile_positions(w):
                tile = arr[y:y + self.INPUT_SIZE, x:x + self.INPUT_SIZE]
                norm = tile / 127.5 - 1.0
                tensor = torch.from_numpy(norm).permute(2, 0, 1).unsqueeze(0).to(self.device)
                with torch.no_grad():
                    out = self._G(tensor).cpu().squeeze().numpy()
                if self.smooth_sigma > 0:
                    out = gaussian_filter(out, sigma=self.smooth_sigma)
                acc[y:y + self.INPUT_SIZE, x:x + self.INPUT_SIZE] += out
                count[y:y + self.INPUT_SIZE, x:x + self.INPUT_SIZE] += 1.0
        return (acc / np.maximum(count, 1.0)).astype(np.float32)
