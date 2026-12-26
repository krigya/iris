"""Makes assets/iris.svg and assets/iris.ico from icon.py:  python assets/make_icon.py [preview.png]"""
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

from PIL import Image, ImageDraw, ImageFont  # noqa: E402

import icon  # noqa: E402

SIZES = (16, 20, 24, 32, 40, 48, 64, 256)


def preview(path: str):
    looks = ("normal", "listening", "muted", "error", "closed")
    font = ImageFont.truetype("segoeui.ttf", 15)
    img = Image.new("RGB", (len(looks) * 210, 480), "#f3f4f7")
    d = ImageDraw.Draw(img)
    d.rectangle((0, 240, img.width, 480), fill="#15171f")
    for i, look in enumerate(looks):
        for y, fg in ((0, "#444"), (240, "#aaa")):
            d.text((i * 210 + 20, y + 10), look, fill=fg, font=font)
            x = i * 210 + 20
            for s, dx, dy in ((128, 0, 40), (32, 140, 50), (24, 144, 96), (16, 148, 136)):
                pic = icon.draw(s, look)
                img.paste(pic, (x + dx, y + dy), pic)
    img.save(path)


if __name__ == "__main__":
    (HERE / "iris.svg").write_text(icon.svg(), encoding="utf-8", newline="\n")
    pics = [icon.draw(s) for s in SIZES]
    pics[-1].save(HERE / "iris.ico", sizes=[(s, s) for s in SIZES], append_images=pics[:-1])
    if len(sys.argv) > 1:
        preview(sys.argv[1])
