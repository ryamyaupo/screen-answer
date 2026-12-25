"""Рисует значок программы: синий кружок с лупой. Запускается один раз при сборке."""
from PIL import Image, ImageDraw


def _frame(size: int) -> Image.Image:
    scale = 8
    big = size * scale
    img = Image.new("RGBA", (big, big), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    pad = big // 12
    d.ellipse([pad, pad, big - pad, big - pad], fill=(52, 152, 219, 255))  # #3498DB, как «loading»
    # Лупа: кольцо и ручка.
    cx, cy, r = big * 0.44, big * 0.42, big * 0.20
    w = max(scale, big // 14)
    d.ellipse([cx - r, cy - r, cx + r, cy + r], outline=(255, 255, 255, 255), width=w)
    a = (cx + r * 0.72, cy + r * 0.72)
    b = (big * 0.74, big * 0.74)
    d.line([a, b], fill=(255, 255, 255, 255), width=int(w * 1.5))
    return img.resize((size, size), Image.LANCZOS)


sizes = [16, 24, 32, 48, 64, 128, 256]
frames = [_frame(s) for s in sizes]
frames[-1].save("assets/icon.ico", sizes=[(s, s) for s in sizes], append_images=frames[:-1])
frames[-1].save("assets/icon-preview.png")
print("icon.ico written", [s for s in sizes])
