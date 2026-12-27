"""Six synthetic byte strings. Write actual measurements to standard output."""
import csv
import sys
from itertools import groupby

SAMPLES = {
    "A": b"A" * 32,
    "B": b"01" * 4,
    "C": b"aaabbc" * 4,
    "D": b"xy" * 8,
    "E": b"x" * 64 + b"z" * 32,
    "F": b"00011" * 2,
}


def encode(data):
    out = bytearray()
    for value, group in groupby(data):
        length = sum(1 for _ in group)
        while length:
            count = min(length, 255)
            out.extend((count, value))
            length -= count
    return bytes(out)


def decode(data):
    return b"".join(bytes([v]) * n for n, v in zip(data[::2], data[1::2]))


def measure(stream):
    rows = csv.writer(stream, lineterminator="\n")
    rows.writerow(["item", "raw_B", "rle_B", "identical"])
    for name, original in SAMPLES.items():
        encoded = encode(original)
        same = decode(encoded) == original
        rows.writerow([name, len(original), len(encoded), int(same)])
        if not same:
            raise ValueError("round-trip failed for " + name)


if __name__ == "__main__":
    measure(sys.stdout)
