"""The committed app icon assets exist and have the expected sizes.

Pillow only; no display is needed.
"""
from pathlib import Path

import pytest

PIL = pytest.importorskip("PIL")
from PIL import Image  # noqa: E402  (only after the skip check)

ASSETS = Path(__file__).resolve().parent.parent / "assets"
EXPECTED = {(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)}


def test_ico_contains_all_sizes():
    with Image.open(ASSETS / "icon.ico") as ico:
        assert ico.format == "ICO"
        assert set(ico.info["sizes"]) == EXPECTED


def test_ico_each_size_loads():
    with Image.open(ASSETS / "icon.ico") as ico:
        for size in sorted(EXPECTED):
            ico.size = size
            ico.load()
            assert ico.size == size


def test_png_is_256_square_rgba():
    with Image.open(ASSETS / "icon.png") as png:
        assert png.format == "PNG"
        assert png.size == (256, 256)
        assert png.mode == "RGBA"
