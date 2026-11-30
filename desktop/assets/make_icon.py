"""Draws the AI Director icon: an ember tile with a clapperboard and a play mark.

    python desktop/assets/make_icon.py      # writes icon.png (1024), icon.ico (16-256) and favicon.png

Drawn at 1024 px and scaled down, so the small sizes stay crisp.
"""

from pathlib import Path

from PIL import Image, ImageDraw

HERE = Path(__file__).resolve().parent
S = 1024


def draw() -> Image.Image:
    img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    # tile: ember, lighter at the top
    grad = Image.new("RGBA", (S, S))
    gd = ImageDraw.Draw(grad)
    top, bottom = (246, 138, 72), (196, 78, 22)
    for y in range(S):
        t = y / (S - 1)
        gd.line([(0, y), (S, y)], fill=tuple(round(a + (b - a) * t) for a, b in zip(top, bottom)) + (255,))
    mask = Image.new("L", (S, S), 0)
    ImageDraw.Draw(mask).rounded_rectangle((40, 40, S - 40, S - 40), radius=230, fill=255)
    img.paste(grad, (0, 0), mask)

    d = ImageDraw.Draw(img)
    ink, dark = (255, 255, 255, 255), (34, 18, 8, 255)
    # clapper stick, tilted open
    stick = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    sd = ImageDraw.Draw(stick)
    sd.rounded_rectangle((232, 300, 800, 400), radius=26, fill=ink)
    for x in range(300, 800, 130):  # stripes
        sd.polygon([(x, 300), (x + 60, 300), (x + 10, 400), (x - 50, 400)], fill=dark)
    stick = stick.rotate(12, center=(232, 400), resample=Image.BICUBIC)
    img.alpha_composite(stick)
    # board
    d.rounded_rectangle((232, 430, 792, 790), radius=48, fill=ink)
    # play mark
    d.polygon([(440, 515), (440, 705), (610, 610)], fill=(196, 78, 22, 255))
    return img


def main() -> None:
    img = draw()
    img.save(HERE / "icon.png")
    img.resize((64, 64), Image.LANCZOS).save(HERE / "favicon.png")
    img.save(HERE / "icon.ico", sizes=[(s, s) for s in (16, 20, 24, 32, 40, 48, 64, 128, 256)])


if __name__ == "__main__":
    main()
