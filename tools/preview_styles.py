#!/usr/bin/env python3
"""Render every card style to data/previews/ and build a contact sheet.

    tools/preview_styles.py
    tools/preview_styles.py --month 2026-11

Writes one PNG per style plus data/previews/contact-sheet.png, and sends
nothing.
"""

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from PIL import Image, ImageDraw  # noqa: E402

from app import cardstyles, config, snapshot  # noqa: E402

THUMB_WIDTH = 480
MARGIN = 24
LABEL_HEIGHT = 44


def save_all(month: str | None = None) -> tuple[Path, list[Path]]:
    view = snapshot.build_view(month)
    target = config.DATA_DIR / "previews"
    target.mkdir(parents=True, exist_ok=True)

    paths: list[Path] = []
    thumbs: list[tuple[str, Image.Image]] = []
    for style in cardstyles.STYLES:
        png = cardstyles.render(view, style)
        path = target / f"{style}.png"
        path.write_bytes(png)
        paths.append(path)
        image = Image.open(path)
        ratio = THUMB_WIDTH / image.width
        thumbs.append((style, image.resize(
            (THUMB_WIDTH, int(image.height * ratio)), Image.LANCZOS)))

    columns = 2
    rows = (len(thumbs) + columns - 1) // columns
    thumb_height = thumbs[0][1].height
    width = columns * THUMB_WIDTH + (columns + 1) * MARGIN
    height = rows * (thumb_height + LABEL_HEIGHT) + (rows + 1) * MARGIN
    sheet = Image.new("RGB", (width, height), (28, 28, 30))
    draw = ImageDraw.Draw(sheet)
    for index, (style, thumb) in enumerate(thumbs):
        col, row = index % columns, index // columns
        x = MARGIN + col * (THUMB_WIDTH + MARGIN)
        y = MARGIN + row * (thumb_height + LABEL_HEIGHT + MARGIN)
        sheet.paste(thumb, (x, y))
        draw.text((x, y + thumb_height + 12), style, fill=(240, 240, 240))
    sheet_path = target / "contact-sheet.png"
    sheet.save(sheet_path)
    return sheet_path, paths


def main() -> int:
    parser = argparse.ArgumentParser(description="Render all card styles.")
    parser.add_argument("--month", metavar="YYYY-MM")
    args = parser.parse_args()
    sheet, paths = save_all(args.month)
    for path in paths:
        print(f"wrote {path}")
    print(f"contact sheet: {sheet}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
