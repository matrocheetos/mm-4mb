#!/usr/bin/env python3
"""Generate build-time 64x32/64x64 CI8 skybox textures for mm-4mb."""

import argparse
import os
import re

HEX64_RE = re.compile(r"0x([0-9a-fA-F]{16})")
INC_RE = re.compile(r'#include\s+"([^"]+/([^/"]+\.ci8\.inc\.c))"')


def parse_rgba16_tlut(path: str) -> list[tuple[int, int, int, int]]:
    with open(path, "r", encoding="utf-8") as f:
        text = f.read()
    palette: list[tuple[int, int, int, int]] = []
    for m in HEX64_RE.finditer(text):
        word = int(m.group(1), 16)
        for shift in (48, 32, 16, 0):
            c16 = (word >> shift) & 0xFFFF
            r = ((c16 >> 11) & 0x1F) * 255 // 31
            g = ((c16 >> 6) & 0x1F) * 255 // 31
            b = ((c16 >> 1) & 0x1F) * 255 // 31
            a = 255 if (c16 & 1) else 0
            palette.append((r, g, b, a))
    if len(palette) != 256:
        raise ValueError(f"{path}: expected 256 TLUT entries, got {len(palette)}")
    return palette


def parse_ci8_inc(path: str, expected_bytes: int) -> list[int]:
    with open(path, "r", encoding="utf-8") as f:
        text = f.read()
    indices: list[int] = []
    for m in HEX64_RE.finditer(text):
        word = int(m.group(1), 16)
        for shift in (56, 48, 40, 32, 24, 16, 8, 0):
            indices.append((word >> shift) & 0xFF)
    if len(indices) != expected_bytes:
        raise ValueError(f"{path}: expected {expected_bytes} bytes, got {len(indices)}")
    return indices


def write_ci8_inc(path: str, indices: list[int]) -> None:
    assert len(indices) % 8 == 0
    words: list[str] = []
    for i in range(0, len(indices), 8):
        w = 0
        for b in indices[i : i + 8]:
            w = (w << 8) | (b & 0xFF)
        words.append(f"0x{w:016X}")
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        for i in range(0, len(words), 4):
            f.write("    " + ", ".join(words[i : i + 4]) + ",\n")


def downsample_2x2_ci8(
    indices: list[int],
    src_w: int,
    src_h: int,
    palette: list[tuple[int, int, int, int]],
    allowed_indices: list[int],
) -> list[int]:
    dst_w = src_w // 2
    dst_h = src_h // 2
    cache: dict[tuple[int, int, int], int] = {}
    out: list[int] = [0] * (dst_w * dst_h)

    for dy in range(dst_h):
        sy = dy * 2
        row0 = sy * src_w
        row1 = (sy + 1) * src_w
        for dx in range(dst_w):
            sx = dx * 2
            p00 = palette[indices[row0 + sx]]
            p01 = palette[indices[row0 + sx + 1]]
            p10 = palette[indices[row1 + sx]]
            p11 = palette[indices[row1 + sx + 1]]
            r = (p00[0] + p01[0] + p10[0] + p11[0] + 2) >> 2
            g = (p00[1] + p01[1] + p10[1] + p11[1] + 2) >> 2
            b = (p00[2] + p01[2] + p10[2] + p11[2] + 2) >> 2
            key = (r, g, b)
            best_idx = cache.get(key)
            if best_idx is None:
                best_dist = 1 << 30
                best_idx = allowed_indices[0]
                for pidx in allowed_indices:
                    pr, pg, pb, _ = palette[pidx]
                    dr = r - pr
                    dg = g - pg
                    db = b - pb
                    d = dr * dr + dg * dg + db * db
                    if d < best_dist:
                        best_dist = d
                        best_idx = pidx
                        if d == 0:
                            break
                cache[key] = best_idx
            out[dy * dst_w + dx] = best_idx
    return out


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--in-c", required=True)
    parser.add_argument("--tlut", required=True)
    parser.add_argument("--build-dir", required=True)
    parser.add_argument("--out-c", required=True)
    args = parser.parse_args()

    palette = parse_rgba16_tlut(args.tlut)
    with open(args.in_c, "r", encoding="utf-8") as f:
        src_c = f.read()

    # Collect all source face files first so color matching stays restricted to this skybox's palette entries
    matches = list(INC_RE.finditer(src_c))
    if len(matches) != 5:
        raise ValueError(f"{args.in_c}: expected 5 skybox face includes, got {len(matches)}")

    loaded_faces: list[tuple[str, str, int, int, list[int]]] = []
    used_indices_set: set[int] = set()
    for idx, m in enumerate(matches):
        inc_rel = m.group(1)
        inc_name = m.group(2)
        in_inc = os.path.join(args.build_dir, inc_name)
        src_w = 128
        src_h = 128 if idx == 4 else 64
        px = parse_ci8_inc(in_inc, src_w * src_h)
        used_indices_set.update(px)
        loaded_faces.append((inc_rel, inc_name, src_w, src_h, px))

    allowed_indices = sorted(used_indices_set)
    out_c = src_c
    for inc_rel, inc_name, src_w, src_h, px in loaded_faces:
        ds = downsample_2x2_ci8(px, src_w, src_h, palette, allowed_indices)
        out_name = inc_name.replace(".ci8.inc.c", "_4mb.ci8.inc.c")
        out_inc = os.path.join(args.build_dir, out_name)
        write_ci8_inc(out_inc, ds)
        out_rel = inc_rel.replace(".ci8.inc.c", "_4mb.ci8.inc.c")
        out_c = out_c.replace(inc_rel, out_rel)

    with open(args.out_c, "w", encoding="utf-8", newline="\n") as f:
        f.write(out_c)


if __name__ == "__main__":
    main()
