from __future__ import annotations

import struct
import sys
import zlib
from pathlib import Path

LONG_EDGE = 1600
GLANCE_EDGE = 240
INK_CONTRAST = 40
INK_SHARE = 0.001


def png(width: int, height: int, rows: list[bytes]) -> bytes:
    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))

    header = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    body = zlib.compress(b"".join(b"\0" + row for row in rows), 1)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) + chunk(b"IDAT", body) + chunk(b"IEND", b"")


def unpacked(image: bytes) -> tuple[int, int, list[bytes]]:
    width, height = struct.unpack(">II", image[16:24])
    start = image.index(b"IDAT")
    data, line = zlib.decompress(image[start + 4:start + 4 + struct.unpack(">I", image[start - 4:start])[0]]), 3 * width + 1
    return width, height, [data[at + 1:at + line] for at in range(0, height * line, line)]


def halves(image: bytes) -> tuple[bytes, bytes, float]:
    width, height, rows = unpacked(image)
    dark = bytes(value < 140 for value in range(256))
    ink = [row.translate(dark).count(1, len(row) // 20, len(row) - len(row) // 20) for row in rows]
    middle, room = height // 2, height // 6
    cut = min(range(middle - room, middle + room), key=lambda at: (sum(ink[max(0, at - 3):at + 4]), abs(at - middle)))
    return png(width, cut, rows[:cut]), png(width, height - cut, rows[cut:]), cut / height


def has_ink(rows: list[bytes]) -> bool:
    top, side = len(rows) // 10, len(rows[0]) // 10
    pixels = b"".join(row[side:len(row) - side] for row in rows[top:len(rows) - top])
    if not pixels:
        return True
    paper = sorted(pixels)[len(pixels) // 2]
    return sum(abs(value - paper) > INK_CONTRAST for value in pixels) > len(pixels) * INK_SHARE


def picture(page, edge: int, **options) -> tuple[int, int, list[bytes]]:
    bitmap = page.render(scale=edge / max(page.get_size()), **options)
    data, line = bytes(bitmap.buffer), bitmap.width * bitmap.n_channels
    return bitmap.width, bitmap.height, [data[start:start + line] for start in range(0, bitmap.stride * bitmap.height, bitmap.stride)]


def main(library: str, source: str, target: str, front: int, back: int, chosen: str = "") -> int:
    sys.path.insert(0, library)
    import pypdfium2
    import pypdfium2.raw as raw

    document = pypdfium2.PdfDocument(source)
    count = len(document)
    wanted = [int(number) for number in chosen.split(",") if int(number) < count] if chosen else [*range(min(count, front)), *range(max(front, count - back), count)]
    for index in wanted:
        try:
            page = document[index]
        except RuntimeError:
            continue
        if not has_ink(picture(page, GLANCE_EDGE, grayscale=True)[2]):
            continue
        image = png(*picture(page, LONG_EDGE, force_bitmap_format=raw.FPDFBitmap_BGR, rev_byteorder=True))
        (Path(target) / f"page-{index + 1:06d}.png").write_bytes(image)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1], sys.argv[2], sys.argv[3], int(sys.argv[4]), int(sys.argv[5]), *sys.argv[6:]))
