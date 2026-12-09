#!/usr/bin/env python3
"""Generate build-time CI8+TLUT title textures for object_mag under mm-4mb."""

import argparse
import os
import re
from collections import Counter

HEX64_RE = re.compile(r"0x([0-9a-fA-F]{16})")


def parse_rgba32_inc(path: str, expected_pixels: int) -> list[tuple[int, int, int, int]]:
    with open(path, "r", encoding="utf-8") as f:
        text = f.read()
    pixels: list[tuple[int, int, int, int]] = []
    for m in HEX64_RE.finditer(text):
        word = int(m.group(1), 16)
        for shift in (32, 0):
            px = (word >> shift) & 0xFFFFFFFF
            r = (px >> 24) & 0xFF
            g = (px >> 16) & 0xFF
            b = (px >> 8) & 0xFF
            a = px & 0xFF
            pixels.append((r, g, b, a))
    if len(pixels) != expected_pixels:
        raise ValueError(f"{path}: expected {expected_pixels} pixels, got {len(pixels)}")
    return pixels


def median_cut_255(counts: dict[tuple[int, int, int], int]) -> list[tuple[int, int, int]]:
    if not counts:
        return [(0, 0, 0)]
    if len(counts) <= 255:
        return list(counts.keys())

    buckets: list[list[tuple[tuple[int, int, int], int]]] = [list(counts.items())]
    while len(buckets) < 255:
        # Pick bucket with largest weighted color range across RGB channels
        best_idx = -1
        best_score = -1
        best_ch = 0
        for i, b in enumerate(buckets):
            if len(b) <= 1:
                continue
            mins = [255, 255, 255]
            maxs = [0, 0, 0]
            total_w = 0
            for (r, g, bl), w in b:
                total_w += w
                if r < mins[0]:
                    mins[0] = r
                if r > maxs[0]:
                    maxs[0] = r
                if g < mins[1]:
                    mins[1] = g
                if g > maxs[1]:
                    maxs[1] = g
                if bl < mins[2]:
                    mins[2] = bl
                if bl > maxs[2]:
                    maxs[2] = bl
            ranges = [maxs[0] - mins[0], maxs[1] - mins[1], maxs[2] - mins[2]]
            ch = max(range(3), key=lambda c: ranges[c])
            score = ranges[ch] * total_w
            if ranges[ch] > 0 and score > best_score:
                best_score = score
                best_idx = i
                best_ch = ch
        if best_idx < 0:
            break
        bucket = sorted(buckets.pop(best_idx), key=lambda item: item[0][best_ch])
        mid = len(bucket) // 2
        buckets.append(bucket[:mid])
        buckets.append(bucket[mid:])

    palette: list[tuple[int, int, int]] = []
    for b in buckets:
        tw = sum(w for _, w in b)
        sr = sum(c[0] * w for c, w in b)
        sg = sum(c[1] * w for c, w in b)
        sb = sum(c[2] * w for c, w in b)
        palette.append((round(sr / tw), round(sg / tw), round(sb / tw)))
    return palette


def convert_to_ci8_tlut(in_path: str, out_path: str, width: int, height: int) -> None:
    pixels = parse_rgba32_inc(in_path, width * height)
    opaque_counts: Counter[tuple[int, int, int]] = Counter()
    for r, g, b, a in pixels:
        if a >= 96:
            opaque_counts[(r, g, b)] += 1

    rgb_pal = median_cut_255(opaque_counts)
    # Build 256-entry RGBA5551 TLUT (index 0 = transparent 0x0000)
    tlut_u16 = [0x0000] * 256
    for idx, (r, g, b) in enumerate(rgb_pal, start=1):
        r5 = (r * 31 + 127) // 255
        g5 = (g * 31 + 127) // 255
        b5 = (b * 31 + 127) // 255
        tlut_u16[idx] = (r5 << 11) | (g5 << 6) | (b5 << 1) | 1

    # Cache exact color -> index lookups
    pal_lookup: dict[tuple[int, int, int], int] = {}
    indices = bytearray(width * height)
    for i, (r, g, b, a) in enumerate(pixels):
        if a < 96:
            indices[i] = 0
            continue
        key = (r, g, b)
        best_idx = pal_lookup.get(key)
        if best_idx is None:
            best_dist = 1 << 30
            best_idx = 1
            for pidx, (pr, pg, pb) in enumerate(rgb_pal, start=1):
                dr = r - pr
                dg = g - pg
                db = b - pb
                d = dr * dr + dg * dg + db * db
                if d < best_dist:
                    best_dist = d
                    best_idx = pidx
                    if d == 0:
                        break
            pal_lookup[key] = best_idx
        indices[i] = best_idx

    # Pack TLUT (256 * u16 = 64 * u64) followed by CI8 indices (W*H bytes = W*H//8 * u64)
    words: list[int] = []
    for i in range(0, 256, 4):
        w = (
            (tlut_u16[i] << 48)
            | (tlut_u16[i + 1] << 32)
            | (tlut_u16[i + 2] << 16)
            | tlut_u16[i + 3]
        )
        words.append(w)

    if len(indices) % 8 != 0:
        raise ValueError(f"Pixel count {len(indices)} is not 8-byte aligned")
    for i in range(0, len(indices), 8):
        w = int.from_bytes(indices[i : i + 8], "big")
        words.append(w)

    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    with open(out_path, "w", encoding="utf-8", newline="\n") as f:
        for i in range(0, len(words), 4):
            chunk = ", ".join(f"0x{w:016X}" for w in words[i : i + 4])
            f.write(f"    {chunk},\n")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--in-c", required=True)
    parser.add_argument("--zelda-in", required=True)
    parser.add_argument("--mask-in", required=True)
    parser.add_argument("--zelda-out", required=True)
    parser.add_argument("--mask-out", required=True)
    parser.add_argument("--out-c", required=True)
    args = parser.parse_args()

    convert_to_ci8_tlut(args.zelda_in, args.zelda_out, 144, 64)
    convert_to_ci8_tlut(args.mask_in, args.mask_out, 128, 112)

    with open(args.in_c, "r", encoding="utf-8") as f:
        src = f.read()

    src = src.replace(
        '#include "object_mag.h"',
        '#include "assets/objects/object_mag/object_mag.h"',
    )
    src = src.replace(
        "assets/objects/object_mag/title_screen_zelda_logo.rgba32.inc.c",
        "assets/objects/object_mag/title_screen_zelda_logo.ci8tlut.inc.c",
    )
    src = src.replace(
        "assets/objects/object_mag/title_screen_majoras_mask.rgba32.inc.c",
        "assets/objects/object_mag/title_screen_majoras_mask.ci8tlut.inc.c",
    )

    os.makedirs(os.path.dirname(args.out_c), exist_ok=True)
    with open(args.out_c, "w", encoding="utf-8", newline="\n") as f:
        f.write(src)


if __name__ == "__main__":
    main()
