"""CycleGAN RGB-to-NDVI inference engine (ResNet-9 generator, G_A checkpoint)."""

from __future__ import annotations

from pathlib import Path
from typing import Union

import numpy as np
import torch
import torch.nn as nn
from PIL import Image
from scipy.ndimage import gaussian_filter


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


class CycleGANNDVI:
    """Inference wrapper for the trained CycleGAN G_A (RGB -> NDVI) model."""

    TILE_SIZE = 512  # native training resolution

    def __init__(
        self,
        checkpoint_path: Union[str, Path],
        device: str = "cpu",
        smooth_sigma: float = 1.5,
        ngf: int = 64,
        n_blocks: int = 9,
    ) -> None:
        self.device = torch.device(device)
        self.smooth_sigma = smooth_sigma
        state = torch.load(checkpoint_path, map_location=self.device, weights_only=False)
        # Handle DataParallel `module.` prefix
        if any(k.startswith("module.") for k in state):
            state = {k[len("module."):]: v for k, v in state.items()}
        self._G = _ResnetGenerator(input_nc=3, output_nc=1, ngf=ngf, n_blocks=n_blocks).to(self.device)
        self._G.load_state_dict(state)
        self._G.eval()
        n_params = sum(p.numel() for p in self._G.parameters())
        print(f"[CycleGANNDVI] loaded {Path(checkpoint_path).name} ({n_params:,} params) on {device}")

    def _run_tile(self, tile_arr: np.ndarray) -> np.ndarray:
        """Run inference on a single HxWx3 float32 array (values 0-255)."""
        norm = tile_arr / 127.5 - 1.0
        t = torch.from_numpy(norm).permute(2, 0, 1).unsqueeze(0).to(self.device)
        with torch.no_grad():
            out = self._G(t).cpu().squeeze().numpy()
        if self.smooth_sigma > 0:
            out = gaussian_filter(out, sigma=self.smooth_sigma)
        return out.astype(np.float32)

    def predict(self, pil_image: Image.Image) -> np.ndarray:
        """Predict NDVI from an RGB PIL image (tiled if larger than TILE_SIZE)."""
        return self.predict_full_res(pil_image)

    def predict_full_res(self, pil_image: Image.Image, overlap: int = 64) -> np.ndarray:
        """Predict NDVI at original resolution using blended TILE_SIZE tiles."""
        arr = np.array(pil_image.convert("RGB"), dtype=np.float32)
        h, w = arr.shape[:2]
        ts = self.TILE_SIZE

        if h <= ts and w <= ts:
            # Pad to tile size, run, then crop back
            padded = np.zeros((ts, ts, 3), dtype=np.float32)
            padded[:h, :w] = arr
            return self._run_tile(padded)[:h, :w]

        step = ts - overlap
        acc = np.zeros((h, w), dtype=np.float32)
        cnt = np.zeros((h, w), dtype=np.float32)

        def positions(dim: int) -> list[int]:
            pts = list(range(0, dim - ts + 1, step))
            if not pts or pts[-1] + ts < dim:
                pts.append(max(0, dim - ts))
            return pts

        for y in positions(h):
            for x in positions(w):
                tile = arr[y:y + ts, x:x + ts]
                th, tw = tile.shape[:2]
                if th < ts or tw < ts:
                    padded = np.zeros((ts, ts, 3), dtype=np.float32)
                    padded[:th, :tw] = tile
                    tile = padded
                out = self._run_tile(tile)[:th, :tw]
                acc[y:y + th, x:x + tw] += out
                cnt[y:y + th, x:x + tw] += 1.0

        return (acc / np.maximum(cnt, 1.0)).astype(np.float32)
