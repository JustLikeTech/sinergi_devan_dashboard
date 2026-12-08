from pathlib import Path

import numpy as np
import pytest

from app.config import BACKEND_DIR
from app.models.analysis import ModelVersion
from app.processing import inference
from app.processing.inference import PipelineError, load_generator, predict_tiled


class FakeGen:
    def __init__(self, fn):
        self.fn, self.shapes = fn, []

    def predict_tile(self, batch):
        self.shapes.append(batch.shape)
        return self.fn(batch).astype(np.float32)


def test_tiled_never_resizes():
    img = np.zeros((600, 700, 3), np.uint8)
    img[:, :350, 0] = 255
    gen = FakeGen(lambda b: np.broadcast_to(b[:, 0].mean(axis=(1, 2), keepdims=True), (b.shape[0],) + b.shape[2:]))
    out = predict_tiled(img, gen)
    assert out.shape == (600, 700)
    assert out[:, :300].mean() > out[:, 400:].mean()


def test_feather_blend_constant():
    gen = FakeGen(lambda b: np.full((b.shape[0],) + b.shape[2:], 0.25))
    out = predict_tiled(np.zeros((600, 700, 3), np.uint8), gen)
    assert np.abs(out - 0.25).max() < 1e-6


@pytest.mark.parametrize("shape", [(100, 80), (1, 1), (300, 40)])
def test_small_image_padded(shape):
    gen = FakeGen(lambda b: np.full((b.shape[0],) + b.shape[2:], 0.1))
    out = predict_tiled(np.zeros(shape + (3,), np.uint8), gen)
    assert out.shape == shape
    assert {s[1:] for s in gen.shapes} == {(3, 256, 256)}


def test_tiles_batched_and_progress():
    gen = FakeGen(lambda b: np.zeros((b.shape[0],) + b.shape[2:]))
    seen = []
    predict_tiled(np.zeros((600, 700, 3), np.uint8), gen, on_progress=seen.append)
    assert seen == sorted(seen) and seen[-1] == 1.0 and len(seen) > 1
    assert max(s[0] for s in gen.shapes) == 8


def test_output_clipped():
    gen = FakeGen(lambda b: np.full((b.shape[0],) + b.shape[2:], 2.0))
    out = predict_tiled(np.zeros((300, 300, 3), np.uint8), gen)
    assert out.max() == 1.0 and out.dtype == np.float32


def test_missing_checkpoint_raises():
    mv = ModelVersion(name="x", family="pix2pix", checkpoint_path="checkpoints/nope.pth")
    with pytest.raises(PipelineError) as e:
        load_generator(mv)
    assert e.value.code == "model_missing"


def test_override():
    gen = FakeGen(lambda b: b)
    inference.set_generator_override(gen)
    try:
        assert load_generator(None) is gen
    finally:
        inference.set_generator_override(None)


@pytest.mark.slow
def test_v4_checkpoint_on_crop():
    from PIL import Image
    mv = ModelVersion(name="pix2pix_v4", family="pix2pix", checkpoint_path="checkpoints/best_G.pth")
    if not (BACKEND_DIR / mv.checkpoint_path).exists():
        pytest.skip("checkpoint tidak ada")
    samples = sorted((BACKEND_DIR / "storage").glob("*.jpg")) + sorted((BACKEND_DIR.parent / "rgb").glob("*.*"))
    if not samples:
        pytest.skip("tidak ada sampel")
    arr = np.asarray(Image.open(samples[0]).convert("RGB"))[:512, :512]
    out = predict_tiled(arr, load_generator(mv))
    assert out.shape == arr.shape[:2] and np.isfinite(out).all()
    assert out.min() >= -1 and out.max() <= 1
