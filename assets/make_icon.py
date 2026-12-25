"""Draw the app icon (red rounded square with a white page) as assets/icon.ico."""
from pathlib import Path

from PIL import Image, ImageDraw


def draw(size: int) -> Image.Image:
    s = size * 4  # draw large, then shrink for smooth edges
    img = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle([0, 0, s - 1, s - 1], radius=int(s * 0.22), fill=(209, 59, 52, 255))
    w = s * 0.085
    x0, y0, x1, y1 = s * 0.30, s * 0.20, s * 0.70, s * 0.80
    fold = s * 0.13
    page = [(x0, y0), (x1 - fold, y0), (x1, y0 + fold), (x1, y1), (x0, y1)]
    d.line(page + [page[0]], fill="white", width=int(w), joint="curve")
    d.line([(x1 - fold, y0), (x1 - fold, y0 + fold), (x1, y0 + fold)], fill="white", width=int(w), joint="curve")
    for i, frac in enumerate((0.50, 0.62)):
        d.line([(x0 + s * 0.08, s * frac), (x1 - s * 0.08 - (s * 0.06 if i else 0), s * frac)], fill="white",
               width=int(w * 0.8))
    return img.resize((size, size), Image.LANCZOS)


if __name__ == "__main__":
    out = Path(__file__).with_name("icon.ico")
    big = draw(256)
    big.save(out, sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
    big.save(out.with_suffix(".png"))
    print("wrote", out)
