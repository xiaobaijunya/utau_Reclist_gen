#!/usr/bin/env python3
"""Regenerate app.ico (requires Pillow; not needed to build the EXEs)."""

from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw


def main() -> None:
    size = 256
    scale = 4
    canvas = Image.new("RGBA", (size * scale, size * scale), (0, 0, 0, 0))
    draw = ImageDraw.Draw(canvas)

    def box(values: tuple[int, int, int, int]):
        return tuple(value * scale for value in values)

    # Rounded blue-teal tile with a simple white waveform and warm accent.
    draw.rounded_rectangle(box((8, 8, 248, 248)), radius=52 * scale, fill="#0B3B60")
    draw.rounded_rectangle(box((18, 18, 238, 238)), radius=44 * scale, fill="#0B5C78")
    bars = (38, 62, 88, 114, 88, 62, 38)
    for index, height in enumerate(bars):
        x = 54 + index * 22
        color = "#FFCE73" if index == 3 else "#F4FBFF"
        draw.rounded_rectangle(
            box((x, 128 - height, x + 12, 128 + height)),
            radius=6 * scale,
            fill=color,
        )
    draw.ellipse(box((186, 38, 216, 68)), fill="#FF8A65")

    canvas.resize((size, size), Image.Resampling.LANCZOS).save(
        Path(__file__).with_name("app.ico"),
        format="ICO",
        sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)],
    )


if __name__ == "__main__":
    main()
