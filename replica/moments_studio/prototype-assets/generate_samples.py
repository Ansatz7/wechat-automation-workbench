"""Generate synthetic image-size samples; no real customer materials."""
from pathlib import Path
import struct
import zlib

SIZES = [(240, 240), (1200, 1200), (800, 400), (400, 800), (300, 1800)]


def chunk(kind, data):
    return struct.pack('>I', len(data)) + kind + data + struct.pack('>I', zlib.crc32(kind + data) & 0xffffffff)


def generate(width, height):
    rows = bytearray()
    for y in range(height):
        rows.append(0)
        for x in range(width):
            # Square grid and central circle make stretching visually apparent.
            border = x < 5 or y < 5 or x >= width - 5 or y >= height - 5
            circle = (x - width / 2) ** 2 + (y - height / 2) ** 2 < (min(width, height) / 4) ** 2
            if border:
                rgb = (35, 55, 80)
            elif circle:
                rgb = (245, 167, 57)
            elif x % 50 < 2 or y % 50 < 2:
                rgb = (92, 143, 157)
            else:
                rgb = (204, 226, 231) if (x // 50 + y // 50) % 2 else (235, 244, 245)
            rows.extend(rgb)
    header = struct.pack('>IIBBBBB', width, height, 8, 2, 0, 0, 0)
    return b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', header) + chunk(b'IDAT', zlib.compress(rows)) + chunk(b'IEND', b'')


if __name__ == '__main__':
    for width, height in SIZES:
        path = Path(__file__).parent / f'sample-{width}x{height}.png'
        path.write_bytes(generate(width, height))
        print(path.name)
