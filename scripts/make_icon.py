"""Draws the app icon and writes assets/icon.ico and assets/icon.png.

Run from the repository root:  python scripts/make_icon.py
The generated files are committed, so builds do not need to run this script.
Requires Pillow.
"""
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter

ICO_SIZES = (16, 24, 32, 48, 64, 128, 256)
MASTER = 1024  # drawn large, then downsampled for smooth edges
ASSETS = Path(__file__).resolve().parent.parent / "assets"


def _gradient(size, top, bottom):
    """Diagonal gradient from top-left (top) to bottom-right (bottom)."""
    grad = Image.linear_gradient("L").resize((size, size))  # vertical 0..255
    diag = Image.linear_gradient("L").rotate(90).resize((size, size))
    mask = Image.blend(grad, diag.transpose(Image.FLIP_LEFT_RIGHT), 0.5)
    return Image.composite(
        Image.new("RGB", (size, size), bottom),
        Image.new("RGB", (size, size), top),
        mask,
    )


def draw_master(size=MASTER):
    s = size
    img = Image.new("RGBA", (s, s), (0, 0, 0, 0))

    # Rounded-square "slide" with a blue to teal gradient.
    pad = int(s * 0.04)
    bg = _gradient(s, (37, 99, 235), (13, 148, 136)).convert("RGBA")
    mask = Image.new("L", (s, s), 0)
    ImageDraw.Draw(mask).rounded_rectangle(
        (pad, pad, s - pad, s - pad), radius=int(s * 0.22), fill=255
    )
    img.paste(bg, (0, 0), mask)

    white = (255, 255, 255, 255)
    soft = (255, 255, 255, 150)
    d = ImageDraw.Draw(img)
    cx = s // 2

    # Microphone capsule.
    cap_w, cap_top, cap_bot = int(s * 0.22), int(s * 0.21), int(s * 0.55)
    d.rounded_rectangle(
        (cx - cap_w // 2, cap_top, cx + cap_w // 2, cap_bot),
        radius=cap_w // 2, fill=white,
    )
    # Cradle arc, stem and base.
    lw = int(s * 0.04)
    ar = int(s * 0.19)
    arc_top = int(s * 0.36)
    d.arc((cx - ar, arc_top, cx + ar, arc_top + 2 * ar + int(s * 0.02)),
          start=0, end=180, fill=white, width=lw)
    stem_top = arc_top + 2 * ar // 2 + int(s * 0.11)
    stem_bot = int(s * 0.745)
    d.rectangle((cx - lw // 2, stem_top, cx + lw // 2, stem_bot), fill=white)
    d.rounded_rectangle(
        (cx - int(s * 0.11), stem_bot - lw // 2, cx + int(s * 0.11), stem_bot + lw // 2),
        radius=lw // 2, fill=white,
    )

    # Sound waves on both sides.
    for i, alpha_col in enumerate((white, soft)):
        r = int(s * (0.28 + 0.1 * i))
        box = (cx - r, int(s * 0.41) - r, cx + r, int(s * 0.41) + r)
        d.arc(box, start=-38, end=38, fill=alpha_col, width=lw)
        d.arc(box, start=142, end=218, fill=alpha_col, width=lw)
    return img


def main():
    ASSETS.mkdir(exist_ok=True)
    master = draw_master()
    sizes = {n: master.resize((n, n), Image.LANCZOS) for n in ICO_SIZES}
    sizes[256].save(ASSETS / "icon.png")
    master.resize((256, 256), Image.LANCZOS).save(
        ASSETS / "icon.ico", format="ICO", sizes=[(n, n) for n in ICO_SIZES]
    )
    print(f"Wrote {ASSETS / 'icon.ico'} and {ASSETS / 'icon.png'}")


if __name__ == "__main__":
    main()
