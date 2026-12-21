#!/usr/bin/env python3
"""Generate a synthetic game frame, so the harness works with no assets.

A real screenshot is always the better test. This exists for two narrower jobs:

* **A canary for `probe_server.py`.** An image containing one known word, used
  to prove the server's vision path is wired up at all.
* **Calibrating `max_edge`.** Every value on the generated HUD is known, so you
  can lower the image size until the model starts misreading it and find where
  the floor is for your model. `sim_chat.py --sweep` automates that.

PNG is written by hand with `zlib` -- no Pillow, no dependencies, consistent
with the rest of the project having none.

    python3 local-test/make_frame.py                  # -> frames/synthetic.png
    python3 local-test/make_frame.py --out /tmp/x.png
"""

from __future__ import annotations

import argparse
import os
import struct
import tempfile
import zlib
from typing import Dict, List, Tuple

# A 5x7 bitmap font. Enough glyphs for a HUD; anything unmapped renders blank.
FONT: Dict[str, List[str]] = {
    "A": ["01110", "10001", "10001", "11111", "10001", "10001", "10001"],
    "B": ["11110", "10001", "11110", "10001", "10001", "10001", "11110"],
    "C": ["01110", "10001", "10000", "10000", "10000", "10001", "01110"],
    "D": ["11110", "10001", "10001", "10001", "10001", "10001", "11110"],
    "E": ["11111", "10000", "11110", "10000", "10000", "10000", "11111"],
    "F": ["11111", "10000", "11110", "10000", "10000", "10000", "10000"],
    "G": ["01110", "10001", "10000", "10111", "10001", "10001", "01111"],
    "H": ["10001", "10001", "11111", "10001", "10001", "10001", "10001"],
    "I": ["11111", "00100", "00100", "00100", "00100", "00100", "11111"],
    "J": ["00111", "00010", "00010", "00010", "00010", "10010", "01100"],
    "K": ["10001", "10010", "10100", "11000", "10100", "10010", "10001"],
    "L": ["10000", "10000", "10000", "10000", "10000", "10000", "11111"],
    "M": ["10001", "11011", "10101", "10101", "10001", "10001", "10001"],
    "N": ["10001", "11001", "10101", "10011", "10001", "10001", "10001"],
    "O": ["01110", "10001", "10001", "10001", "10001", "10001", "01110"],
    "P": ["11110", "10001", "10001", "11110", "10000", "10000", "10000"],
    "Q": ["01110", "10001", "10001", "10001", "10101", "10010", "01101"],
    "R": ["11110", "10001", "10001", "11110", "10100", "10010", "10001"],
    "S": ["01111", "10000", "10000", "01110", "00001", "00001", "11110"],
    "T": ["11111", "00100", "00100", "00100", "00100", "00100", "00100"],
    "U": ["10001", "10001", "10001", "10001", "10001", "10001", "01110"],
    "V": ["10001", "10001", "10001", "10001", "10001", "01010", "00100"],
    "W": ["10001", "10001", "10001", "10101", "10101", "11011", "10001"],
    "X": ["10001", "01010", "00100", "00100", "00100", "01010", "10001"],
    "Y": ["10001", "01010", "00100", "00100", "00100", "00100", "00100"],
    "Z": ["11111", "00001", "00010", "00100", "01000", "10000", "11111"],
    "0": ["01110", "10001", "10011", "10101", "11001", "10001", "01110"],
    "1": ["00100", "01100", "00100", "00100", "00100", "00100", "01110"],
    "2": ["01110", "10001", "00001", "00010", "00100", "01000", "11111"],
    "3": ["11111", "00010", "00100", "00010", "00001", "10001", "01110"],
    "4": ["00010", "00110", "01010", "10010", "11111", "00010", "00010"],
    "5": ["11111", "10000", "11110", "00001", "00001", "10001", "01110"],
    "6": ["00110", "01000", "10000", "11110", "10001", "10001", "01110"],
    "7": ["11111", "00001", "00010", "00100", "01000", "01000", "01000"],
    "8": ["01110", "10001", "10001", "01110", "10001", "10001", "01110"],
    "9": ["01110", "10001", "10001", "01111", "00001", "00010", "01100"],
    " ": ["00000"] * 7,
    "/": ["00001", "00010", "00010", "00100", "01000", "01000", "10000"],
    ":": ["00000", "00100", "00100", "00000", "00100", "00100", "00000"],
    "-": ["00000", "00000", "00000", "11111", "00000", "00000", "00000"],
    ".": ["00000", "00000", "00000", "00000", "00000", "01100", "01100"],
    "%": ["11001", "11010", "00010", "00100", "01000", "01011", "10011"],
    "!": ["00100", "00100", "00100", "00100", "00100", "00000", "00100"],
}

RGB = Tuple[int, int, int]


class Canvas:
    def __init__(self, width: int, height: int, background: RGB = (0, 0, 0)) -> None:
        self.width = width
        self.height = height
        self.pixels = bytearray(bytes(background) * (width * height))

    def _set(self, x: int, y: int, colour: RGB) -> None:
        if 0 <= x < self.width and 0 <= y < self.height:
            offset = (y * self.width + x) * 3
            self.pixels[offset : offset + 3] = bytes(colour)

    def rect(self, x: int, y: int, w: int, h: int, colour: RGB) -> None:
        for row in range(max(0, y), min(self.height, y + h)):
            start = (row * self.width + max(0, x)) * 3
            count = min(self.width, x + w) - max(0, x)
            if count > 0:
                self.pixels[start : start + count * 3] = bytes(colour) * count

    def outline(self, x: int, y: int, w: int, h: int, colour: RGB, thickness: int = 2) -> None:
        self.rect(x, y, w, thickness, colour)
        self.rect(x, y + h - thickness, w, thickness, colour)
        self.rect(x, y, thickness, h, colour)
        self.rect(x + w - thickness, y, thickness, h, colour)

    def vertical_gradient(self, top: RGB, bottom: RGB, until: int) -> None:
        for y in range(min(until, self.height)):
            t = y / max(1, until - 1)
            colour = tuple(int(top[i] + (bottom[i] - top[i]) * t) for i in range(3))
            self.rect(0, y, self.width, 1, colour)  # type: ignore[arg-type]

    def text(
        self,
        message: str,
        x: int,
        y: int,
        colour: RGB,
        scale: int = 2,
        shadow: bool = True,
    ) -> int:
        """Draw `message`, returning the x coordinate just past it."""
        cursor = x
        for character in message.upper():
            glyph = FONT.get(character)
            if glyph is None:
                cursor += 6 * scale
                continue
            for row, bits in enumerate(glyph):
                for column, bit in enumerate(bits):
                    if bit != "1":
                        continue
                    px = cursor + column * scale
                    py = y + row * scale
                    if shadow:
                        self.rect(px + scale, py + scale, scale, scale, (0, 0, 0))
                    self.rect(px, py, scale, scale, colour)
            cursor += 6 * scale
        return cursor


def write_png(path: str, canvas: Canvas) -> str:
    stride = canvas.width * 3
    raw = bytearray()
    for y in range(canvas.height):
        raw.append(0)  # filter type 0 (None)
        raw.extend(canvas.pixels[y * stride : (y + 1) * stride])

    def chunk(tag: bytes, data: bytes) -> bytes:
        return (
            struct.pack(">I", len(data))
            + tag
            + data
            + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)
        )

    header = struct.pack(">IIBBBBB", canvas.width, canvas.height, 8, 2, 0, 0, 0)
    with open(path, "wb") as handle:
        handle.write(b"\x89PNG\r\n\x1a\n")
        handle.write(chunk(b"IHDR", header))
        handle.write(chunk(b"IDAT", zlib.compress(bytes(raw), 6)))
        handle.write(chunk(b"IEND", b""))
    return path


#: What the generated frame says, so callers can check the model's answers.
GROUND_TRUTH = {
    "health": "72/100",
    "level": "14",
    "gold": "1250",
    "quest": "FIND THE OLD BRIDGE",
    "zone": "NORTHWATCH FEN",
    "weapon": "IRON HALBERD",
}


def build_frame(width: int = 1280, height: int = 720) -> Canvas:
    """A crude but deterministic pseudo-game frame with a readable HUD."""
    canvas = Canvas(width, height)

    horizon = int(height * 0.55)
    canvas.vertical_gradient((28, 42, 78), (128, 104, 96), horizon)
    canvas.rect(0, horizon, width, height - horizon, (38, 52, 34))

    # Hills, back to front, so the scene is not a flat colour field.
    for index, (offset, lift, shade) in enumerate(
        ((0, 40, (48, 60, 52)), (320, 70, (40, 54, 44)), (700, 55, (34, 48, 38)))
    ):
        peak = horizon - lift
        for x in range(width):
            distance = abs(x - (offset + 200))
            top = peak + int(distance * 0.35)
            if top < horizon:
                canvas.rect(x, top, 1, horizon - top, shade)

    # Trees.
    for x in (140, 210, 980, 1120, 1180):
        canvas.rect(x, horizon - 60, 10, 60, (46, 34, 26))
        canvas.rect(x - 24, horizon - 110, 58, 60, (30, 60, 36))

    # A path, to give the scene some depth cue.
    for y in range(horizon, height):
        t = (y - horizon) / max(1, height - horizon)
        half = int(18 + t * 150)
        canvas.rect(width // 2 - half, y, half * 2, 1, (94, 82, 62))

    # --- HUD -------------------------------------------------------------
    gold = (232, 196, 96)
    white = (240, 240, 240)

    # Health bar, filled to the fraction the label claims.
    canvas.rect(40, 40, 320, 28, (18, 18, 18))
    canvas.rect(44, 44, int(312 * 0.72), 20, (176, 48, 48))
    canvas.outline(40, 40, 320, 28, (208, 208, 208), 2)
    canvas.text(f"HEALTH {GROUND_TRUTH['health']}", 48, 78, white, scale=3)

    canvas.text(f"LEVEL {GROUND_TRUTH['level']}", 48, 118, gold, scale=3)
    canvas.text(f"GOLD {GROUND_TRUTH['gold']}", 48, 158, gold, scale=3)

    # Minimap.
    canvas.rect(width - 220, 40, 180, 180, (16, 24, 20))
    canvas.outline(width - 220, 40, 180, 180, (208, 208, 208), 2)
    canvas.rect(width - 136, 124, 12, 12, (232, 64, 64))
    canvas.text(GROUND_TRUTH["zone"], width - 216, 228, white, scale=2)

    # Quest tracker.
    canvas.text("QUEST", width - 460, 280, gold, scale=2)
    canvas.text(GROUND_TRUTH["quest"], width - 460, 306, white, scale=2)

    # Equipped weapon, bottom right.
    canvas.rect(width - 300, height - 110, 260, 70, (20, 20, 24))
    canvas.outline(width - 300, height - 110, 260, 70, (150, 150, 150), 2)
    canvas.text(GROUND_TRUTH["weapon"], width - 288, height - 84, white, scale=2)

    # Subtitle bar.
    canvas.rect(0, height - 190, width, 46, (0, 0, 0))
    canvas.text("THE BRIDGE FELL LONG AGO TRAVELLER", 180, height - 176, white, scale=2)

    return canvas


def write_canary_frame(word: str) -> str:
    """A small image containing one word, for the vision smoke test."""
    canvas = Canvas(640, 360, (24, 28, 40))
    canvas.rect(40, 40, 560, 280, (16, 18, 26))
    canvas.outline(40, 40, 560, 280, (200, 200, 200), 3)
    canvas.text(word, 110, 150, (250, 220, 90), scale=7)
    path = os.path.join(tempfile.mkdtemp(prefix="decky-llm-canary-"), "canary.png")
    return write_png(path, canvas)


def main() -> int:
    here = os.path.dirname(os.path.abspath(__file__))
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument(
        "--out", default=os.path.join(here, "frames", "synthetic.png"), help="Output path"
    )
    parser.add_argument("--width", type=int, default=1280)
    parser.add_argument("--height", type=int, default=720)
    args = parser.parse_args()

    os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
    write_png(args.out, build_frame(args.width, args.height))

    print(f"Wrote {args.out} ({os.path.getsize(args.out) / 1024:.0f} KB)")
    print("\nGround truth, for checking the model's answers:")
    for key, value in GROUND_TRUTH.items():
        print(f"  {key:8} {value}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
