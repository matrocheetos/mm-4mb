#!/usr/bin/env python3
"""Build-time texture optimization for objects and paired scene/room assets under mm-4mb."""

import argparse
import os
import re
from collections import Counter

HEX64_RE = re.compile(r"0x([0-9a-fA-F]{16})")
WORD_RE = re.compile(r"\b[A-Za-z_][A-Za-z0-9_]*\b")


def read_words(path: str) -> list[int]:
    with open(path, "r", encoding="utf-8") as f:
        text = f.read()
    return [int(m.group(1), 16) for m in HEX64_RE.finditer(text)]


def write_words(path: str, words: list[int]) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        for i in range(0, len(words), 4):
            chunk = ", ".join(f"0x{w:016X}" for w in words[i : i + 4])
            f.write(f"    {chunk},\n")


def pack_bytes_to_u64(data: bytes) -> list[int]:
    if len(data) % 8 != 0:
        raise ValueError(f"Buffer length {len(data)} is not 8-byte aligned")
    return [int.from_bytes(data[i : i + 8], "big") for i in range(0, len(data), 8)]


def convert_i8_to_i4(in_path: str, out_path: str) -> int:
    words = read_words(in_path)
    raw = b"".join(w.to_bytes(8, "big") for w in words)
    out = bytearray(len(raw) // 2)
    for i in range(0, len(raw), 2):
        n0 = (raw[i] + 8) >> 4
        if n0 > 15:
            n0 = 15
        n1 = (raw[i + 1] + 8) >> 4
        if n1 > 15:
            n1 = 15
        out[i // 2] = (n0 << 4) | n1
    write_words(out_path, pack_bytes_to_u64(bytes(out)))
    return len(raw) - len(out)


def convert_ia16_to_ia8(in_path: str, out_path: str) -> int:
    words = read_words(in_path)
    raw = b"".join(w.to_bytes(8, "big") for w in words)
    out = bytearray(len(raw) // 2)
    for i in range(0, len(raw), 2):
        intensity = (raw[i] + 8) >> 4
        if intensity > 15:
            intensity = 15
        alpha = (raw[i + 1] + 8) >> 4
        if alpha > 15:
            alpha = 15
        out[i // 2] = (intensity << 4) | alpha
    write_words(out_path, pack_bytes_to_u64(bytes(out)))
    return len(raw) - len(out)


def convert_ia8_to_ia4(in_path: str, out_path: str) -> int:
    words = read_words(in_path)
    raw = b"".join(w.to_bytes(8, "big") for w in words)
    out = bytearray(len(raw) // 2)
    for i in range(0, len(raw), 2):
        p0, p1 = raw[i], raw[i + 1]
        i0 = (((p0 >> 4) & 0xF) * 7 + 7) // 15
        a0 = 1 if (p0 & 0xF) >= 8 else 0
        i1 = (((p1 >> 4) & 0xF) * 7 + 7) // 15
        a1 = 1 if (p1 & 0xF) >= 8 else 0
        out[i // 2] = (((i0 << 1) | a0) << 4) | ((i1 << 1) | a1)
    write_words(out_path, pack_bytes_to_u64(bytes(out)))
    return len(raw) - len(out)


def convert_rgba32_to_rgba16(in_path: str, out_path: str) -> int:
    words = read_words(in_path)
    raw = b"".join(w.to_bytes(8, "big") for w in words)
    out = bytearray(len(raw) // 2)
    for i in range(0, len(raw), 4):
        r, g, b, a = raw[i], raw[i + 1], raw[i + 2], raw[i + 3]
        r5 = (r * 31 + 127) // 255
        g5 = (g * 31 + 127) // 255
        b5 = (b * 31 + 127) // 255
        a1 = 1 if a >= 128 else 0
        px = (r5 << 11) | (g5 << 6) | (b5 << 1) | a1
        j = i // 2
        out[j] = (px >> 8) & 0xFF
        out[j + 1] = px & 0xFF
    write_words(out_path, pack_bytes_to_u64(bytes(out)))
    return len(raw) - len(out)


def median_cut_palette(counts: dict[tuple[int, int, int], int], max_colors: int) -> list[tuple[int, int, int]]:
    if not counts:
        return [(0, 0, 0)]
    if len(counts) <= max_colors:
        return list(counts.keys())

    buckets: list[list[tuple[tuple[int, int, int], int]]] = [list(counts.items())]
    while len(buckets) < max_colors:
        best_idx = -1
        best_score = -1
        best_ch = 0
        for i, b in enumerate(buckets):
            if len(b) <= 1:
                continue
            mins = [31, 31, 31]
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


def _quantize_ci_batch(
    per_file_pixels: list[list[tuple[int, int, int, int]]],
    out_paths: list[str],
    max_colors: int,
) -> tuple[int, list[int]]:
    counts: Counter[tuple[int, int, int]] = Counter()
    has_transparent = False
    for pixels in per_file_pixels:
        for r5, g5, b5, a1 in pixels:
            if a1 == 0:
                has_transparent = True
            else:
                counts[(r5, g5, b5)] += 1

    max_opaque = (max_colors - 1) if has_transparent else max_colors
    rgb_pal = median_cut_palette(counts, max_opaque)
    tlut = [0x0000] * max_colors
    start_idx = 1 if has_transparent else 0
    for idx, (r5, g5, b5) in enumerate(rgb_pal, start=start_idx):
        tlut[idx] = (r5 << 11) | (g5 << 6) | (b5 << 1) | 1

    cache: dict[tuple[int, int, int], int] = {}
    is_4bit = max_colors <= 16
    total_out = 0
    for pixels, out_path in zip(per_file_pixels, out_paths):
        idx_buf = bytearray(len(pixels))
        for i, (r5, g5, b5, a1) in enumerate(pixels):
            if a1 == 0:
                idx_buf[i] = 0
                continue
            key = (r5, g5, b5)
            best_idx = cache.get(key)
            if best_idx is None:
                best_dist = 1 << 30
                best_idx = start_idx
                for pidx, (pr, pg, pb) in enumerate(rgb_pal, start=start_idx):
                    d = (r5 - pr) ** 2 + (g5 - pg) ** 2 + (b5 - pb) ** 2
                    if d < best_dist:
                        best_dist = d
                        best_idx = pidx
                        if d == 0:
                            break
                cache[key] = best_idx
            idx_buf[i] = best_idx
        if is_4bit:
            packed = bytearray(len(idx_buf) // 2)
            for i in range(0, len(idx_buf), 2):
                packed[i // 2] = (idx_buf[i] << 4) | idx_buf[i + 1]
            out_bytes = bytes(packed)
        else:
            out_bytes = bytes(idx_buf)
        write_words(out_path, pack_bytes_to_u64(out_bytes))
        total_out += len(out_bytes)

    tlut_words = [
        (tlut[i] << 48) | (tlut[i + 1] << 32) | (tlut[i + 2] << 16) | tlut[i + 3]
        for i in range(0, max_colors, 4)
    ]
    return total_out, tlut_words


def _load_rgba16_pixels(in_path: str) -> tuple[int, list[tuple[int, int, int, int]]]:
    words = read_words(in_path)
    raw = b"".join(w.to_bytes(8, "big") for w in words)
    pixels: list[tuple[int, int, int, int]] = []
    for i in range(0, len(raw), 2):
        px = (raw[i] << 8) | raw[i + 1]
        pixels.append(((px >> 11) & 0x1F, (px >> 6) & 0x1F, (px >> 1) & 0x1F, px & 1))
    return len(raw), pixels


def _load_ci8_pixels(in_path: str, pal_inc_path: str) -> tuple[int, list[tuple[int, int, int, int]]]:
    words = read_words(in_path)
    raw = b"".join(w.to_bytes(8, "big") for w in words)
    pal_words = read_words(pal_inc_path)
    pal_u16: list[int] = []
    for w in pal_words:
        pal_u16.extend(((w >> 48) & 0xFFFF, (w >> 32) & 0xFFFF, (w >> 16) & 0xFFFF, w & 0xFFFF))
    pixels: list[tuple[int, int, int, int]] = []
    for idx in raw:
        px = pal_u16[idx] if idx < len(pal_u16) else 0
        pixels.append(((px >> 11) & 0x1F, (px >> 6) & 0x1F, (px >> 1) & 0x1F, px & 1))
    return len(raw), pixels


def convert_rgba16_batch_to_ci8(in_paths: list[str], out_paths: list[str]) -> tuple[int, list[int]]:
    per_file_pixels: list[list[tuple[int, int, int, int]]] = []
    total_raw = 0
    for in_path in in_paths:
        raw_len, pixels = _load_rgba16_pixels(in_path)
        total_raw += raw_len
        per_file_pixels.append(pixels)
    total_out, tlut_words = _quantize_ci_batch(per_file_pixels, out_paths, 256)
    return total_raw - total_out - 512, tlut_words


def convert_ci8_batch_to_ci4(in_paths: list[str], pal_inc_path: str, out_paths: list[str]) -> tuple[int, list[int]]:
    per_file_pixels: list[list[tuple[int, int, int, int]]] = []
    total_raw = 0
    for in_path in in_paths:
        raw_len, pixels = _load_ci8_pixels(in_path, pal_inc_path)
        total_raw += raw_len
        per_file_pixels.append(pixels)
    total_out, tlut_words = _quantize_ci_batch(per_file_pixels, out_paths, 16)
    return total_raw - total_out - 32, tlut_words


def convert_rgba16_to_ci4(in_path: str, out_path: str) -> tuple[int, list[int]]:
    raw_len, pixels = _load_rgba16_pixels(in_path)
    total_out, tlut_words = _quantize_ci_batch([pixels], [out_path], 16)
    return raw_len - total_out - 32, tlut_words


def convert_ci8_to_ci4(in_path: str, pal_inc_path: str, out_path: str) -> tuple[int, list[int]]:
    raw_len, pixels = _load_ci8_pixels(in_path, pal_inc_path)
    total_out, tlut_words = _quantize_ci_batch([pixels], [out_path], 16)
    return raw_len - total_out - 32, tlut_words


def collect_external_refs(
    src_dir: str,
    assets_dir: str,
    skip_paths: set[str],
    candidate_syms: set[str],
) -> set[str]:
    if not candidate_syms:
        return set()
    refs: set[str] = set()
    norm_skip = {os.path.normpath(p) for p in skip_paths if p}
    for root_dir in (src_dir, assets_dir):
        if not os.path.isdir(root_dir):
            continue
        for root, _, files in os.walk(root_dir):
            for fn in files:
                if not fn.endswith((".c", ".h")) or fn.endswith(".inc.c"):
                    continue
                p = os.path.normpath(os.path.join(root, fn))
                if p in norm_skip:
                    continue
                with open(p, "r", encoding="utf-8", errors="ignore") as f:
                    txt = f.read()
                refs.update(candidate_syms.intersection(WORD_RE.findall(txt)))
    return refs


def split_top_level_calls(body: str) -> list[str]:
    items: list[str] = []
    cur: list[str] = []
    depth = 0
    for ch in body:
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
        if ch == "," and depth == 0:
            items.append("".join(cur))
            cur = []
        else:
            cur.append(ch)
    tail = "".join(cur)
    if tail.strip():
        items.append(tail)
    return items


def split_args(arg_str: str) -> list[str]:
    return [a.strip() for a in split_top_level_calls(arg_str)]


def rewrite_local_includes(text: str, local_dir: str, rel_dir: str) -> str:
    if not os.path.isdir(local_dir):
        return text
    headers = {fn for fn in os.listdir(local_dir) if fn.endswith(".h")}
    if not headers:
        return text

    def sub_inc(m: re.Match) -> str:
        hdr = m.group(1)
        if hdr in headers:
            return f'#include "{rel_dir}/{hdr}"'
        return m.group(0)

    return re.sub(r'#include\s+"([^"/]+)"', sub_inc, text)


def make_gfx_rewriter(
    conversions: dict[str, tuple[str, str, list[int] | None]],
    dropped_pal256: set[str],
    extern_ci4_syms: set[str],
    extern_i4_syms: set[str],
    seg_ci8_groups: dict[str, str],
    seg_batches: dict[tuple[str, str], tuple[str, str | None, str | None]],
    rewritten_lut_indices: dict[str, set[int]] | None = None,
    modified_dls: set[str] | None = None,
):
    load_prefixes = (
        "gsDPLoadTextureBlock(",
        "gsDPLoadTextureBlock_4b(",
        "gsDPLoadMultiBlock(",
        "gsDPLoadMultiBlock_4b(",
        "gsDPSetTextureImage(",
    )
    pipe_dirty_macros = (
        "gsSP1Triangle",
        "gsSP2Triangles",
        "gsSP1Quadrangle",
        "gsSPDisplayList",
        "gsSPBranchList",
    )

    def rewrite_gfx_block(gm: re.Match) -> str:
        hdr, dl_name, body, ftr = gm.groups()
        entries = split_top_level_calls(body)
        parsed: list[tuple[str, list[str] | None, str, str]] = []
        for entry in entries:
            stripped = entry.strip()
            indent_match = re.match(r"^(\s*)", entry)
            indent = indent_match.group(1) if indent_match else "\n    "
            m_call = re.match(r"^(gs(?:DP|SP)\w+)\((.*)\)$", stripped, re.DOTALL)
            if m_call:
                parsed.append((m_call.group(1), split_args(m_call.group(2)), entry, indent))
            else:
                parsed.append(("", None, entry, indent))

        # Determine which pal256 call indices can be suppressed because all CI loads under them are converted
        suppress_pal_idx: set[int] = set()
        cur_pal_idx: int | None = None
        cur_pal_has_unconv = False
        cur_pal_has_conv = False
        for idx_e, (cname, cargs, _, _) in enumerate(parsed):
            if cname == "gsDPLoadTLUT_pal256":
                if cur_pal_idx is not None and cur_pal_has_conv and not cur_pal_has_unconv:
                    suppress_pal_idx.add(cur_pal_idx)
                cur_pal_idx = idx_e
                cur_pal_has_unconv = False
                cur_pal_has_conv = False
            elif cname == "gsDPSetTextureLUT" and cargs and "G_TT_NONE" in cargs[0]:
                if cur_pal_idx is not None and cur_pal_has_conv and not cur_pal_has_unconv:
                    suppress_pal_idx.add(cur_pal_idx)
                cur_pal_idx = None
                cur_pal_has_unconv = False
                cur_pal_has_conv = False
            elif cname == "gsDPLoadTextureBlock" and cargs:
                sym = cargs[0]
                if sym in conversions and conversions[sym][0] == "ci8->ci4":
                    cur_pal_has_conv = True
                elif len(cargs) > 1 and "G_IM_FMT_CI" in cargs[1]:
                    cur_pal_has_unconv = True
        if cur_pal_idx is not None and cur_pal_has_conv and not cur_pal_has_unconv:
            suppress_pal_idx.add(cur_pal_idx)

        new_entries: list[str] = []
        lut_state: str | None = None
        our_lut_active = False
        dirty_pipe = False
        changed = False
        last_tile0_ci4: tuple[str, int, int] | None = None
        inserted_luts: set[int] = set()

        def emit_set_lut(target_mode: str, indent: str, mark_ours: bool) -> None:
            nonlocal lut_state, our_lut_active, dirty_pipe, changed
            if dirty_pipe:
                new_entries.append(f"{indent}gsDPPipeSync()")
                dirty_pipe = False
            inserted_luts.add(len(new_entries))
            new_entries.append(f"{indent}gsDPSetTextureLUT({target_mode})")
            lut_state = "RGBA16" if target_mode == "G_TT_RGBA16" else "NONE"
            our_lut_active = mark_ours and (target_mode == "G_TT_RGBA16")
            changed = True

        for idx_e, (macro, cargs, entry, indent) in enumerate(parsed):
            stripped = entry.strip()
            if idx_e in suppress_pal_idx or (macro == "gsDPLoadTLUT_pal256" and cargs and cargs[0] in dropped_pal256):
                changed = True
                last_tile0_ci4 = None
                continue

            if macro == "gsDPLoadTextureBlock" and cargs and (dl_name, cargs[0]) in seg_batches:
                conv_kind, b_tlut, b_pal = seg_batches[(dl_name, cargs[0])]
                changed = True
                if conv_kind == "rgba16->ci8":
                    if lut_state != "RGBA16":
                        emit_set_lut("G_TT_RGBA16", indent, mark_ours=True)
                    else:
                        our_lut_active = True
                    new_entries.append(f"{indent}gsDPLoadTLUT_pal256({b_tlut})")
                    cargs[1] = "G_IM_FMT_CI"
                    cargs[2] = "G_IM_SIZ_8b"
                    new_entries.append(f"{indent}{macro}({', '.join(cargs)})")
                elif conv_kind == "ci8->ci4":
                    if new_entries and b_pal and f"gsDPLoadTLUT_pal256({b_pal})" in new_entries[-1]:
                        new_entries.pop()
                    if lut_state != "RGBA16":
                        emit_set_lut("G_TT_RGBA16", indent, mark_ours=True)
                    else:
                        our_lut_active = True
                    new_entries.append(f"{indent}gsDPLoadTLUT_pal16(0, {b_tlut})")
                    rem = ", ".join([cargs[0], "G_IM_FMT_CI"] + cargs[3:])
                    new_entries.append(f"{indent}gsDPLoadTextureBlock_4b({rem})")
                elif conv_kind == "i8->i4":
                    if our_lut_active or lut_state == "RGBA16":
                        emit_set_lut("G_TT_NONE", indent, mark_ours=False)
                    rem = ", ".join(cargs[:2] + cargs[3:])
                    new_entries.append(f"{indent}gsDPLoadTextureBlock_4b({rem})")
                elif conv_kind == "ia8->ia4":
                    if our_lut_active or lut_state == "RGBA16":
                        emit_set_lut("G_TT_NONE", indent, mark_ours=False)
                    rem = ", ".join(cargs[:2] + cargs[3:])
                    new_entries.append(f"{indent}gsDPLoadTextureBlock_4b({rem})")
                elif conv_kind == "ia16->ia8":
                    if our_lut_active or lut_state == "RGBA16":
                        emit_set_lut("G_TT_NONE", indent, mark_ours=False)
                    cargs[2] = "G_IM_SIZ_8b"
                    new_entries.append(f"{indent}{macro}({', '.join(cargs)})")
                last_tile0_ci4 = None
                continue

            if macro == "gsDPLoadTextureBlock" and cargs and cargs[0] in seg_ci8_groups:
                tlut_sym = seg_ci8_groups[cargs[0]]
                changed = True
                if lut_state != "RGBA16":
                    emit_set_lut("G_TT_RGBA16", indent, mark_ours=True)
                else:
                    our_lut_active = True
                new_entries.append(f"{indent}gsDPLoadTLUT_pal256({tlut_sym})")
                cargs[1] = "G_IM_FMT_CI"
                cargs[2] = "G_IM_SIZ_8b"
                new_entries.append(f"{indent}{macro}({', '.join(cargs)})")
                last_tile0_ci4 = None
                continue

            if macro in ("gsDPLoadTextureBlock", "gsDPLoadMultiBlock") and cargs:
                sym = cargs[0]
                conv_kind = (
                    conversions[sym][0]
                    if sym in conversions
                    else (
                        "rgba16->ci4"
                        if sym in extern_ci4_syms
                        else ("i8->i4" if sym in extern_i4_syms else None)
                    )
                )
                if conv_kind is not None:
                    changed = True
                    if conv_kind in ("i8->i4", "ia8->ia4"):
                        if our_lut_active or lut_state == "RGBA16":
                            emit_set_lut("G_TT_NONE", indent, mark_ours=False)
                        if macro == "gsDPLoadTextureBlock":
                            rem = ", ".join(cargs[:2] + cargs[3:])
                            new_entries.append(f"{indent}gsDPLoadTextureBlock_4b({rem})")
                        else:
                            rem = ", ".join(cargs[:4] + cargs[5:])
                            new_entries.append(f"{indent}gsDPLoadMultiBlock_4b({rem})")
                        last_tile0_ci4 = None
                        continue
                    elif conv_kind in ("ia16->ia8", "rgba32->rgba16"):
                        if our_lut_active or lut_state == "RGBA16":
                            emit_set_lut("G_TT_NONE", indent, mark_ours=False)
                        siz_idx = 4 if macro == "gsDPLoadMultiBlock" else 2
                        cargs[siz_idx] = "G_IM_SIZ_8b" if conv_kind == "ia16->ia8" else "G_IM_SIZ_16b"
                        new_entries.append(f"{indent}{macro}({', '.join(cargs)})")
                        last_tile0_ci4 = None
                        continue
                    elif conv_kind == "rgba16->ci4":
                        if macro == "gsDPLoadTextureBlock":
                            if lut_state != "RGBA16":
                                emit_set_lut("G_TT_RGBA16", indent, mark_ours=True)
                            else:
                                our_lut_active = True
                            new_entries.append(f"{indent}gsDPLoadTLUT_pal16(0, {sym}_tlut)")
                            rem = ", ".join([cargs[0], "G_IM_FMT_CI"] + cargs[3:])
                            new_entries.append(f"{indent}gsDPLoadTextureBlock_4b({rem})")
                            last_tile0_ci4 = (sym, int(cargs[3], 0), int(cargs[4], 0))
                            continue
                        elif macro == "gsDPLoadMultiBlock" and last_tile0_ci4 is not None:
                            if lut_state != "RGBA16":
                                emit_set_lut("G_TT_RGBA16", indent, mark_ours=True)
                            else:
                                our_lut_active = True
                            s0, w0, h0 = last_tile0_ci4
                            if sym == s0:
                                tmem1 = 0
                                pal1 = 0
                            else:
                                tmem1 = (w0 * h0) // 16
                                pal1 = 1
                                new_entries.append(f"{indent}gsDPLoadTLUT_pal16(1, {sym}_tlut)")
                            rem = ", ".join(
                                [cargs[0], f"0x{tmem1:04X}", cargs[2], "G_IM_FMT_CI", cargs[5], cargs[6], str(pal1)]
                                + cargs[8:]
                            )
                            new_entries.append(f"{indent}gsDPLoadMultiBlock_4b({rem})")
                            continue
                    elif conv_kind == "ci8->ci4":
                        if lut_state != "RGBA16":
                            emit_set_lut("G_TT_RGBA16", indent, mark_ours=True)
                        else:
                            our_lut_active = True
                        new_entries.append(f"{indent}gsDPLoadTLUT_pal16(0, {sym}_tlut)")
                        rem = ", ".join([cargs[0], "G_IM_FMT_CI"] + cargs[3:])
                        new_entries.append(f"{indent}gsDPLoadTextureBlock_4b({rem})")
                        last_tile0_ci4 = None
                        continue

            last_tile0_ci4 = None

            if macro == "gsDPSetTextureLUT":
                if cargs and "G_TT_NONE" in cargs[0]:
                    lut_state = "NONE"
                    our_lut_active = False
                elif cargs and ("G_TT_RGBA16" in cargs[0] or "G_TT_IA16" in cargs[0]):
                    lut_state = "RGBA16"
                    our_lut_active = False
            elif macro in ("gsDPLoadTLUT_pal16", "gsDPLoadTLUT_pal256", "gsDPLoadTLUTCmd"):
                if lut_state == "NONE":
                    emit_set_lut("G_TT_RGBA16", indent, mark_ours=False)
            elif stripped.startswith(load_prefixes):
                is_ci_load = "G_IM_FMT_CI" in stripped
                is_tlut_tex_img = False
                if macro == "gsDPSetTextureImage":
                    for look_idx in range(idx_e + 1, min(len(parsed), idx_e + 6)):
                        look_macro = parsed[look_idx][0]
                        if look_macro.startswith("gsDPLoadTLUT"):
                            is_tlut_tex_img = True
                            break
                        if look_macro in (
                            "gsDPLoadBlock",
                            "gsDPLoadTile",
                            "gsDPLoadTextureBlock",
                            "gsDPLoadTextureBlock_4b",
                            "gsDPLoadMultiBlock",
                            "gsDPLoadMultiBlock_4b",
                            "gsSP1Triangle",
                            "gsSP2Triangles",
                            "gsSP1Quadrangle",
                            "gsSPEndDisplayList",
                            "gsSPBranchList",
                        ):
                            break
                if is_ci_load:
                    if lut_state == "NONE":
                        emit_set_lut("G_TT_RGBA16", indent, mark_ours=False)
                elif not is_tlut_tex_img:
                    if our_lut_active or lut_state == "RGBA16":
                        emit_set_lut("G_TT_NONE", indent, mark_ours=False)
            elif macro == "gsDPSetTile" and "G_IM_FMT_CI" in stripped:
                if lut_state == "NONE":
                    emit_set_lut("G_TT_RGBA16", indent, mark_ours=False)
            elif stripped.startswith("gsSPEndDisplayList(") or stripped.startswith("gsSPBranchList("):
                if our_lut_active:
                    emit_set_lut("G_TT_NONE", indent, mark_ours=False)

            new_entries.append(entry)
            if macro == "gsDPPipeSync":
                dirty_pipe = False
            elif macro in pipe_dirty_macros:
                dirty_pipe = True

        if not changed:
            return gm.group(0)
        if modified_dls is not None:
            modified_dls.add(dl_name)
        if rewritten_lut_indices is not None and inserted_luts:
            rewritten_lut_indices[dl_name] = inserted_luts
        return hdr + ",".join(new_entries) + ("," if body.rstrip().endswith(",") else "") + ftr

    return rewrite_gfx_block


def validate_generated_dls(
    c_text: str,
    label: str,
    modified_dls: set[str] | None = None,
    rewritten_lut_indices: dict[str, set[int]] | None = None,
) -> None:
    gfx_block_re = re.compile(r"Gfx\s+(\w+)\[\]\s*=\s*\{(.*?)\n?\};", re.DOTALL)
    load_macros = (
        "gsDPLoadTextureBlock",
        "gsDPLoadTextureBlock_4b",
        "gsDPLoadMultiBlock",
        "gsDPLoadMultiBlock_4b",
    )
    tri_macros = ("gsSP1Triangle", "gsSP2Triangles", "gsSP1Quadrangle")

    for gm in gfx_block_re.finditer(c_text):
        dl_name, body = gm.group(1), gm.group(2)
        lut_state: str | None = None
        dirty_draw = False
        dirty_pipe = False
        is_mod = modified_dls is not None and dl_name in modified_dls
        inserted_luts = (rewritten_lut_indices or {}).get(dl_name, set())
        entries = split_top_level_calls(body)

        for idx_e, entry in enumerate(entries):
            stripped = entry.strip()
            m_call = re.match(r"^(gs(?:DP|SP)\w+)\((.*)\)$", stripped, re.DOTALL)
            if not m_call:
                continue
            macro, arg_str = m_call.group(1), m_call.group(2)

            if macro == "gsDPPipeSync":
                dirty_draw = False
                dirty_pipe = False
            elif macro in tri_macros:
                dirty_draw = True
                dirty_pipe = True
            elif macro in ("gsSPDisplayList", "gsSPBranchList"):
                dirty_pipe = True
            elif macro == "gsDPSetTextureLUT":
                if idx_e in inserted_luts and (dirty_draw or dirty_pipe):
                    raise RuntimeError(
                        f"validate_generated_dls[{label}] {dl_name}: rewriter-inserted {stripped} without preceding gsDPPipeSync()"
                    )
                if dirty_draw and is_mod and idx_e in inserted_luts:
                    raise RuntimeError(
                        f"validate_generated_dls[{label}] {dl_name}: {stripped} after draw without gsDPPipeSync()"
                    )
                lut_state = "RGBA16" if ("G_TT_RGBA16" in arg_str or "G_TT_IA16" in arg_str) else "NONE"
            elif macro in load_macros:
                if "G_IM_FMT_CI" in stripped:
                    if lut_state == "NONE":
                        raise RuntimeError(
                            f"validate_generated_dls[{label}] {dl_name}: CI load under G_TT_NONE: {stripped}"
                        )
                elif any(fmt in stripped for fmt in ("G_IM_FMT_RGBA", "G_IM_FMT_IA", "G_IM_FMT_I")):
                    if is_mod and lut_state == "RGBA16":
                        raise RuntimeError(
                            f"validate_generated_dls[{label}] {dl_name}: non-CI load under G_TT_RGBA16: {stripped}"
                        )


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--in-c", required=True)
    parser.add_argument("--in-h", required=True)
    parser.add_argument("--build-dir", required=True)
    parser.add_argument("--out-c", required=True)
    parser.add_argument("--rel-dir", default="assets/objects/gameplay_keep")
    parser.add_argument("--header-name", default=None)
    parser.add_argument("--min-ci4-bytes", type=int, default=256)
    parser.add_argument("--dl-in-c", default=None)
    parser.add_argument("--dl-out-c", default=None)
    parser.add_argument("--tlut-header-out", default=None)
    parser.add_argument("--tlut-header-inc", default=None)
    parser.add_argument("--allow-ext-tlut", default="")
    parser.add_argument("--extern-ci4", default="")
    parser.add_argument("--extern-i4", default="")
    parser.add_argument("--force-i4", default="")
    parser.add_argument("--stub-unused", default="")
    parser.add_argument("--seg-group", action="append", default=[])
    parser.add_argument("--seg-batch", action="append", default=[])
    parser.add_argument("--src-dir", default="src")
    parser.add_argument("--assets-dir", default="extracted/n64-us/assets")
    args = parser.parse_args()

    rel_dir = args.rel_dir.strip("/")
    header_name = args.header_name or os.path.basename(args.in_h)
    allow_ext_tlut = {s.strip() for s in args.allow_ext_tlut.split(",") if s.strip()}
    extern_ci4_syms = {s.strip() for s in args.extern_ci4.split(",") if s.strip()}
    extern_i4_syms = {s.strip() for s in args.extern_i4.split(",") if s.strip()}
    force_i4_syms = {s.strip() for s in args.force_i4.split(",") if s.strip()}
    stub_unused_syms = {s.strip() for s in args.stub_unused.split(",") if s.strip()}
    seg_groups_spec: list[tuple[str, list[str]]] = []
    for sg in args.seg_group:
        if ":" in sg:
            seg_addr, syms_csv = sg.split(":", 1)
            syms = [s.strip() for s in syms_csv.split(",") if s.strip()]
            if syms:
                seg_groups_spec.append((seg_addr.strip(), syms))
    seg_batches_spec: list[tuple[list[str], str, str, str, list[str]]] = []
    for sb in args.seg_batch:
        parts = sb.split(":", 4)
        if len(parts) == 5:
            dls = [s.strip() for s in parts[0].split(",") if s.strip()]
            syms = [s.strip() for s in parts[4].split(",") if s.strip()]
            if dls and syms:
                seg_batches_spec.append((dls, parts[1].strip(), parts[2].strip(), parts[3].strip(), syms))
    seg_group_all_syms = {s for _, syms in seg_groups_spec for s in syms} | {
        s for _, _, _, _, syms in seg_batches_spec for s in syms
    }

    inc_re = re.compile(
        rf'(u64\s+(\w+)\[\]\s*=\s*\{{\s*\n?\s*#include\s+"{re.escape(rel_dir)}/([^"/]+\.(rgba32|rgba16|ci8|ci4|ia16|ia8|ia4|i8|i4)\.inc\.c)"\s*\n?\s*\}};)'
    )

    with open(args.in_c, "r", encoding="utf-8") as f:
        tex_src = f.read()

    paired_mode = args.dl_in_c is not None
    dl_src = ""
    skip_paths = {args.in_c, args.in_h}
    if paired_mode:
        if not args.dl_out_c:
            raise ValueError("--dl-out-c is required when --dl-in-c is set")
        with open(args.dl_in_c, "r", encoding="utf-8") as f:
            dl_src = f.read()
        skip_paths.add(args.dl_in_c)
        dl_in_h = args.dl_in_c[:-2] + ".h" if args.dl_in_c.endswith(".c") else ""
        if dl_in_h and os.path.exists(dl_in_h):
            skip_paths.add(dl_in_h)

    decl_matches = list(inc_re.finditer(tex_src))
    candidate_syms = {m.group(2) for m in decl_matches}
    src_refs = collect_external_refs(args.src_dir, "", skip_paths, candidate_syms)
    asset_refs = collect_external_refs("", args.assets_dir, skip_paths, candidate_syms)
    ext_refs = src_refs | (asset_refs - allow_ext_tlut)

    combined_texts = [tex_src, dl_src] if paired_mode else [tex_src]
    gfx_block_re = re.compile(r"(Gfx\s+(\w+)\[\]\s*=\s*\{)(.*?)(\n?\};)", re.DOTALL)

    has_multiblock_syms: set[str] = set()
    mb_partners: dict[str, set[str]] = {}
    mb_bad: set[str] = set()
    detail_lod_syms: set[str] = set()
    all_uses: dict[str, list[tuple[str, list[str]]]] = {}
    ci8_pals: dict[str, set[str]] = {}
    token_counts: Counter[str] = Counter()

    for blob in combined_texts:
        blob_no_inc = re.sub(r"^\s*#include\s+.*$", "", blob, flags=re.MULTILINE)
        token_counts.update(WORD_RE.findall(blob_no_inc))
        for gm in gfx_block_re.finditer(blob):
            body = gm.group(3)
            dl_uses_detail_lod = ("G_TD_DETAIL" in body) or ("G_TL_LOD" in body)
            cmds: list[tuple[str, list[str]]] = []
            for entry in split_top_level_calls(body):
                stripped = entry.strip()
                cm = re.match(r"^(gs(?:DP|SP)\w+)\((.*)\)$", stripped, re.DOTALL)
                if cm:
                    cmds.append((cm.group(1), split_args(cm.group(2))))
            cur_pal256: str | None = None
            for idx_cmd, (cm_name, cm_args) in enumerate(cmds):
                if cm_name.startswith("gsDP") and cm_args and re.fullmatch(r"\w+", cm_args[0]):
                    all_uses.setdefault(cm_args[0], []).append((cm_name, cm_args))
                    if dl_uses_detail_lod:
                        detail_lod_syms.add(cm_args[0])
                        mb_bad.add(cm_args[0])
                if cm_name == "gsDPLoadTLUT_pal256" and cm_args and re.fullmatch(r"\w+", cm_args[0]):
                    cur_pal256 = cm_args[0]
                elif cm_name == "gsDPSetTextureLUT" and cm_args and "G_TT_NONE" in cm_args[0]:
                    cur_pal256 = None
                elif (
                    cm_name == "gsDPLoadTextureBlock"
                    and len(cm_args) >= 3
                    and "G_IM_FMT_CI" in cm_args[1]
                    and "G_IM_SIZ_8b" in cm_args[2]
                    and re.fullmatch(r"\w+", cm_args[0])
                ):
                    if cur_pal256 is not None:
                        ci8_pals.setdefault(cm_args[0], set()).add(cur_pal256)
                if cm_name in ("gsDPLoadMultiBlock", "gsDPLoadMultiBlock_4b") and cm_args and re.fullmatch(r"\w+", cm_args[0]):
                    s1 = cm_args[0]
                    has_multiblock_syms.add(s1)
                    prev_tex0 = None
                    for p_idx in range(idx_cmd - 1, max(-1, idx_cmd - 5), -1):
                        pn, pa = cmds[p_idx]
                        if pn in ("gsDPLoadTextureBlock", "gsDPLoadTextureBlock_4b"):
                            prev_tex0 = (pn, pa)
                            break
                        if pn in ("gsSP2Triangles", "gsSP1Triangle", "gsSPEndDisplayList", "gsSPBranchList"):
                            break
                    if cm_name == "gsDPLoadMultiBlock_4b" or prev_tex0 is None or prev_tex0[0] != "gsDPLoadTextureBlock":
                        mb_bad.add(s1)
                        if prev_tex0 and re.fullmatch(r"\w+", prev_tex0[1][0]):
                            mb_bad.add(prev_tex0[1][0])
                    else:
                        s0 = prev_tex0[1][0]
                        if re.fullmatch(r"\w+", s0):
                            mb_partners.setdefault(s0, set()).add(s1)
                            mb_partners.setdefault(s1, set()).add(s0)
                            if (
                                len(prev_tex0[1]) != 12
                                or len(cm_args) != 14
                                or "G_IM_FMT_RGBA" not in prev_tex0[1][1]
                                or "G_IM_SIZ_16b" not in prev_tex0[1][2]
                                or "G_IM_FMT_RGBA" not in cm_args[3]
                                or "G_IM_SIZ_16b" not in cm_args[4]
                            ):
                                mb_bad.add(s0)
                                mb_bad.add(s1)
                            else:
                                w0, h0 = int(prev_tex0[1][3], 0), int(prev_tex0[1][4], 0)
                                w1, h1 = int(cm_args[5], 0), int(cm_args[6], 0)
                                needed = (w0 * h0 // 2) if s0 == s1 else ((w0 * h0 // 2) + (w1 * h1 // 2))
                                if needed > 2048:
                                    mb_bad.add(s0)
                                    mb_bad.add(s1)
                elif cm_name == "gsDPLoadTextureBlock" and cm_args and re.fullmatch(r"\w+", cm_args[0]):
                    for nxt_idx in range(idx_cmd + 1, min(idx_cmd + 6, len(cmds))):
                        nxt_name, _ = cmds[nxt_idx]
                        if nxt_name in ("gsDPLoadMultiBlock", "gsDPLoadMultiBlock_4b"):
                            has_multiblock_syms.add(cm_args[0])
                            break
                        if nxt_name in (
                            "gsSP2Triangles",
                            "gsSP1Triangle",
                            "gsDPLoadTextureBlock",
                            "gsDPLoadTextureBlock_4b",
                            "gsSPEndDisplayList",
                            "gsSPBranchList",
                        ):
                            break

    decl_by_sym = {m.group(2): (m.group(3), m.group(4)) for m in decl_matches}
    # Mark any multiblock partner that isn't an eligible local rgba16 symbol as bad, then close over graph
    for s in list(has_multiblock_syms):
        if s not in decl_by_sym or decl_by_sym[s][1] != "rgba16" or s in ext_refs or not all_uses.get(s):
            mb_bad.add(s)
    changed_mb = True
    while changed_mb:
        changed_mb = False
        for s, ps in mb_partners.items():
            if s not in mb_bad and any(p in mb_bad for p in ps):
                mb_bad.add(s)
                changed_mb = True

    conversions: dict[str, tuple[str, str, list[int] | None]] = {}
    ci8_chosen_pal: dict[str, str] = {}
    total_saved = 0
    counts_by_conv: Counter[str] = Counter()

    # Handle explicit segment-0x08/0x09 CI8 eye/sprite batches first
    seg_ci8_groups: dict[str, str] = {}
    seg_batches: dict[tuple[str, str], tuple[str, str | None, str | None]] = {}
    seg_tlut_defs: list[tuple[str, list[int]]] = []
    batch_replaced_pals: set[str] = set()
    for seg_addr, syms in seg_groups_spec:
        valid_group = True
        in_paths_g: list[str] = []
        out_paths_g: list[str] = []
        out_rels_g: list[str] = []
        for s in syms:
            if s not in decl_by_sym or decl_by_sym[s][1] != "rgba16":
                valid_group = False
                break
            inc_rel = decl_by_sym[s][0]
            ip = os.path.join(args.build_dir, inc_rel)
            if not os.path.exists(ip):
                valid_group = False
                break
            op_rel = inc_rel.removesuffix(".rgba16.inc.c") + ".ci8.opt.inc.c"
            in_paths_g.append(ip)
            out_rels_g.append(op_rel)
            out_paths_g.append(os.path.join(args.build_dir, op_rel))
        if valid_group and in_paths_g:
            saved, tlut_words = convert_rgba16_batch_to_ci8(in_paths_g, out_paths_g)
            seg_tag = re.sub(r"[^0-9a-fA-F]", "", seg_addr) or "08"
            tlut_sym = f"mm4mb_seg_{seg_tag}_tlut"
            seg_ci8_groups[seg_addr] = tlut_sym
            seg_tlut_defs.append((tlut_sym, tlut_words))
            for s, op_rel in zip(syms, out_rels_g):
                conversions[s] = ("seg_rgba16->ci8", op_rel, None)
                counts_by_conv["seg_rgba16->ci8"] += 1
            total_saved += saved

    for b_idx, (dls, seg_addr, b_conv_raw, pal_sym, syms) in enumerate(seg_batches_spec):
        b_conv = b_conv_raw.replace("_to_", "->")
        src_fmt, dst_ext = b_conv.split("->", 1)
        in_paths_b: list[str] = []
        out_paths_b: list[str] = []
        out_rels_b: list[str] = []
        valid_b = True
        for s in syms:
            if s not in decl_by_sym or decl_by_sym[s][1] != src_fmt:
                valid_b = False
                break
            inc_rel = decl_by_sym[s][0]
            ip = os.path.join(args.build_dir, inc_rel)
            if not os.path.exists(ip):
                valid_b = False
                break
            op_rel = inc_rel.removesuffix(f".{src_fmt}.inc.c") + f".{dst_ext}.opt.inc.c"
            in_paths_b.append(ip)
            out_rels_b.append(op_rel)
            out_paths_b.append(os.path.join(args.build_dir, op_rel))
        if not valid_b or not in_paths_b:
            continue
        b_tlut_sym: str | None = None
        if b_conv == "rgba16->ci8":
            saved, tlut_words = convert_rgba16_batch_to_ci8(in_paths_b, out_paths_b)
            b_tlut_sym = f"mm4mb_batch_{b_idx}_tlut"
            seg_tlut_defs.append((b_tlut_sym, tlut_words))
        elif b_conv == "ci8->ci4":
            if pal_sym not in decl_by_sym:
                continue
            pal_path = os.path.join(args.build_dir, decl_by_sym[pal_sym][0])
            if not os.path.exists(pal_path):
                continue
            saved, tlut_words = convert_ci8_batch_to_ci4(in_paths_b, pal_path, out_paths_b)
            b_tlut_sym = f"mm4mb_batch_{b_idx}_tlut"
            seg_tlut_defs.append((b_tlut_sym, tlut_words))
            batch_replaced_pals.add(pal_sym)
        elif b_conv == "i8->i4":
            saved = sum(convert_i8_to_i4(ip, op) for ip, op in zip(in_paths_b, out_paths_b))
        elif b_conv == "ia8->ia4":
            saved = sum(convert_ia8_to_ia4(ip, op) for ip, op in zip(in_paths_b, out_paths_b))
        elif b_conv == "ia16->ia8":
            saved = sum(convert_ia16_to_ia8(ip, op) for ip, op in zip(in_paths_b, out_paths_b))
        else:
            continue
        for dl in dls:
            seg_batches[(dl, seg_addr)] = (b_conv, b_tlut_sym, None if pal_sym == "-" else pal_sym)
        for s, op_rel in zip(syms, out_rels_b):
            conversions[s] = (f"batch_{b_conv}", op_rel, None)
            counts_by_conv[f"batch_{b_conv}"] += 1
        total_saved += saved

    stubbed_syms: set[str] = set()
    for sym in sorted(stub_unused_syms):
        if sym in ext_refs or sym in conversions or sym not in decl_by_sym:
            continue
        if token_counts[sym] != 1:
            continue
        inc_path = os.path.join(args.build_dir, decl_by_sym[sym][0])
        if os.path.exists(inc_path):
            raw_bytes = len(read_words(inc_path)) * 8
            if raw_bytes > 8:
                stubbed_syms.add(sym)
                total_saved += raw_bytes - 8
                counts_by_conv["stub_unused"] += 1

    for m in decl_matches:
        _full_decl, sym, inc_rel, fmt = m.groups()
        if sym in seg_group_all_syms or sym in stubbed_syms or (sym in ext_refs and sym not in force_i4_syms):
            continue
        inc_path = os.path.join(args.build_dir, inc_rel)
        if not os.path.exists(inc_path):
            continue
        uses = all_uses.get(sym, [])
        if sym in allow_ext_tlut and sym not in src_refs and not uses and fmt == "rgba16":
            raw_bytes = len(read_words(inc_path)) * 8
            if raw_bytes >= args.min_ci4_bytes:
                base_stem = inc_rel.removesuffix(f".{fmt}.inc.c")
                opt_rel = f"{base_stem}.ci4.opt.inc.c"
                saved, tlut_words = convert_rgba16_to_ci4(inc_path, os.path.join(args.build_dir, opt_rel))
                conversions[sym] = ("rgba16->ci4", opt_rel, tlut_words)
                total_saved += saved
                counts_by_conv["rgba16->ci4"] += 1
            continue
        if not uses or sym in detail_lod_syms:
            continue

        # Ensure symbol appears ONLY in its own array declaration + matched gsDP calls
        if sym not in force_i4_syms and token_counts[sym] != 1 + len(uses):
            continue

        if fmt in ("i8", "ia16", "ia8", "rgba32") or (fmt == "rgba16" and sym in has_multiblock_syms and sym not in mb_bad):
            allowed = {"gsDPLoadTextureBlock", "gsDPLoadMultiBlock"}
        else:
            allowed = {"gsDPLoadTextureBlock"}
        if any(u_macro not in allowed for u_macro, _ in uses):
            continue

        valid_dims = True
        raw_bytes = len(read_words(inc_path)) * 8
        for u_macro, u_args in uses:
            if u_macro == "gsDPLoadTextureBlock":
                if len(u_args) != 12:
                    valid_dims = False
                    break
                w, h = int(u_args[3], 0), int(u_args[4], 0)
            else:
                if len(u_args) != 14:
                    valid_dims = False
                    break
                w, h = int(u_args[5], 0), int(u_args[6], 0)

            if fmt == "i8" and (w % 16 != 0 or (w * h) % 16 != 0 or w * h != raw_bytes):
                valid_dims = False
                break
            if fmt == "ia16" and (w % 8 != 0 or (w * h * 2) != raw_bytes):
                valid_dims = False
                break
            if fmt == "ia8" and (w % 16 != 0 or (w * h) % 16 != 0 or w * h != raw_bytes):
                valid_dims = False
                break
            if fmt == "rgba32" and (w % 4 != 0 or (w * h * 4) != raw_bytes):
                valid_dims = False
                break
            if fmt == "rgba16" and (
                raw_bytes < args.min_ci4_bytes or w % 16 != 0 or (w * h) % 16 != 0 or w * h * 2 != raw_bytes
            ):
                valid_dims = False
                break
            if fmt == "ci8" and (
                raw_bytes < 128 or w % 16 != 0 or (w * h) % 16 != 0 or w * h != raw_bytes
            ):
                valid_dims = False
                break
        if not valid_dims:
            continue

        if fmt == "rgba16" and sym in mb_bad:
            continue
        if fmt == "ci8" and sym in has_multiblock_syms:
            continue

        base_stem = inc_rel.removesuffix(f".{fmt}.inc.c")
        if fmt == "i8":
            opt_rel = f"{base_stem}.i4.opt.inc.c"
            saved = convert_i8_to_i4(inc_path, os.path.join(args.build_dir, opt_rel))
            conversions[sym] = ("i8->i4", opt_rel, None)
        elif fmt == "ia16":
            opt_rel = f"{base_stem}.ia8.opt.inc.c"
            saved = convert_ia16_to_ia8(inc_path, os.path.join(args.build_dir, opt_rel))
            conversions[sym] = ("ia16->ia8", opt_rel, None)
        elif fmt == "ia8":
            opt_rel = f"{base_stem}.ia4.opt.inc.c"
            saved = convert_ia8_to_ia4(inc_path, os.path.join(args.build_dir, opt_rel))
            conversions[sym] = ("ia8->ia4", opt_rel, None)
        elif fmt == "rgba32":
            opt_rel = f"{base_stem}.rgba16.opt.inc.c"
            saved = convert_rgba32_to_rgba16(inc_path, os.path.join(args.build_dir, opt_rel))
            conversions[sym] = ("rgba32->rgba16", opt_rel, None)
        elif fmt == "rgba16":
            opt_rel = f"{base_stem}.ci4.opt.inc.c"
            saved, tlut_words = convert_rgba16_to_ci4(inc_path, os.path.join(args.build_dir, opt_rel))
            conversions[sym] = ("rgba16->ci4", opt_rel, tlut_words)
        elif fmt == "ci8":
            pals = ci8_pals.get(sym, set())
            if len(pals) != 1:
                continue
            pal_sym = next(iter(pals))
            if pal_sym not in decl_by_sym:
                continue
            pal_inc_rel, pal_fmt = decl_by_sym[pal_sym]
            if pal_fmt not in ("rgba16", "ia16"):
                continue
            pal_inc_path = os.path.join(args.build_dir, pal_inc_rel)
            if not os.path.exists(pal_inc_path):
                continue
            opt_rel = f"{base_stem}.ci4.opt.inc.c"
            saved, tlut_words = convert_ci8_to_ci4(inc_path, pal_inc_path, os.path.join(args.build_dir, opt_rel))
            conversions[sym] = ("ci8->ci4", opt_rel, tlut_words)
            ci8_chosen_pal[sym] = pal_sym
        else:
            continue

        total_saved += saved
        counts_by_conv[conversions[sym][0]] += 1

    # Drop unused 256-entry TLUTs when every CI consumer under them was converted
    pals_still_needed: set[str] = set()
    for blob in combined_texts:
        for gm in gfx_block_re.finditer(blob):
            dl_name_chk = gm.group(2)
            cur_pal: str | None = None
            for entry in split_top_level_calls(gm.group(3)):
                cm = re.match(r"^(gs(?:DP|SP)\w+)\((.*)\)$", entry.strip(), re.DOTALL)
                if not cm:
                    continue
                cname, cargs = cm.group(1), split_args(cm.group(2))
                if cname == "gsDPLoadTLUT_pal256" and cargs:
                    cur_pal = cargs[0]
                elif cname == "gsDPSetTextureLUT" and cargs and "G_TT_NONE" in cargs[0]:
                    cur_pal = None
                elif cname == "gsDPLoadTextureBlock" and len(cargs) >= 2 and "G_IM_FMT_CI" in cargs[1]:
                    if (
                        cargs[0] not in conversions
                        and (dl_name_chk, cargs[0]) not in seg_batches
                        and cur_pal is not None
                    ):
                        pals_still_needed.add(cur_pal)

    dropped_pal256: set[str] = set()
    for pal_sym in (set(ci8_chosen_pal.values()) | batch_replaced_pals):
        if pal_sym in ext_refs or pal_sym in conversions or pal_sym in pals_still_needed:
            continue
        puses = all_uses.get(pal_sym, [])
        if puses and all(m == "gsDPLoadTLUT_pal256" for m, _ in puses) and token_counts[pal_sym] == 1 + len(puses):
            pal_inc_rel, _ = decl_by_sym[pal_sym]
            pal_inc_path = os.path.join(args.build_dir, pal_inc_rel)
            if os.path.exists(pal_inc_path):
                dropped_pal256.add(pal_sym)
                total_saved += len(read_words(pal_inc_path)) * 8
                counts_by_conv["tlut256_dropped"] += 1

    def replace_decl(m: re.Match) -> str:
        full_decl, sym, inc_rel, _fmt = m.groups()
        if sym in dropped_pal256:
            return f"/* 4MB ci4: dropped unused {sym} */"
        if sym in stubbed_syms:
            return f"u64 {sym}[] = {{ 0 }};"
        if sym not in conversions:
            return full_decl
        _kind, opt_rel, tlut_words = conversions[sym]
        new_decl = full_decl.replace(inc_rel, opt_rel)
        if tlut_words is not None:
            tlut_hex = ", ".join(f"0x{w:016X}" for w in tlut_words)
            storage = "" if (paired_mode or sym in allow_ext_tlut) else "static "
            tlut_def = f"{storage}u64 {sym}_tlut[4] = {{ {tlut_hex} }};\n\n"
            return tlut_def + new_decl
        return new_decl

    modified_dls: set[str] = set()
    rewritten_lut_indices: dict[str, set[int]] = {}
    rewriter = make_gfx_rewriter(
        conversions,
        dropped_pal256,
        extern_ci4_syms,
        extern_i4_syms,
        seg_ci8_groups,
        seg_batches,
        rewritten_lut_indices=rewritten_lut_indices,
        modified_dls=modified_dls,
    )
    local_dir = os.path.dirname(args.in_c)

    tex_src = inc_re.sub(replace_decl, tex_src)
    tex_src = gfx_block_re.sub(rewriter, tex_src)
    tex_src = rewrite_local_includes(tex_src, local_dir, rel_dir)

    tlut_syms = [
        sym for sym, (_k, _opt, tw) in sorted(conversions.items()) if tw is not None
    ]
    exported_tlut_syms = [
        sym for sym in tlut_syms if (paired_mode or sym in allow_ext_tlut)
    ]
    internal_tlut_syms = [
        sym for sym in tlut_syms if sym not in exported_tlut_syms
    ]
    h_inc = f'#include "{rel_dir}/{header_name}"'

    if args.tlut_header_out:
        os.makedirs(os.path.dirname(args.tlut_header_out), exist_ok=True)
        with open(args.tlut_header_out, "w", encoding="utf-8", newline="\n") as hf:
            hf.write("/* Auto-generated 4MB CI4 TLUT declarations */\n")
            for sym in exported_tlut_syms:
                hf.write(f"extern u64 {sym}_tlut[4];\n")

    if paired_mode:
        tlut_hdr_inc = args.tlut_header_inc
        if tlut_hdr_inc and exported_tlut_syms:
            tex_src = tex_src.replace(h_inc, f'{h_inc}\n#include "{tlut_hdr_inc}"', 1)

        dl_src = gfx_block_re.sub(rewriter, dl_src)
        dl_src = rewrite_local_includes(dl_src, local_dir, rel_dir)
        if tlut_hdr_inc and exported_tlut_syms:
            dl_src = dl_src.replace(h_inc, f'{h_inc}\n#include "{tlut_hdr_inc}"', 1)

        validate_generated_dls(
            dl_src,
            os.path.basename(args.dl_out_c),
            modified_dls=modified_dls,
            rewritten_lut_indices=rewritten_lut_indices,
        )
        os.makedirs(os.path.dirname(args.dl_out_c), exist_ok=True)
        with open(args.dl_out_c, "w", encoding="utf-8", newline="\n") as df:
            df.write(dl_src)
    else:
        header_additions: list[str] = []
        if args.tlut_header_inc and extern_ci4_syms:
            header_additions.append(f'#include "{args.tlut_header_inc}"')
        if internal_tlut_syms:
            header_additions.extend(f"static u64 {sym}_tlut[4];" for sym in internal_tlut_syms)
        if exported_tlut_syms:
            header_additions.extend(f"extern u64 {sym}_tlut[4];" for sym in exported_tlut_syms)
        for seg_tlut_sym, seg_words in seg_tlut_defs:
            seg_hex = ", ".join(f"0x{w:016X}" for w in seg_words)
            header_additions.append(f"static u64 {seg_tlut_sym}[{len(seg_words)}] = {{\n    {seg_hex}\n}};")
        # Resolve vanilla hardcoded segment 0x04 (gameplay_keep) limb DLs that shift under 4MB optimization
        hardcoded_gk_syms = {
            "0x04005360": "gZoraMaskDL",
            "0x040056C0": "gDekuMaskDL",
            "0x04005A10": "gGoronMaskDL",
        }
        replaced_gk = False
        for hex_addr, sym_name in hardcoded_gk_syms.items():
            if hex_addr in tex_src:
                tex_src = tex_src.replace(hex_addr, sym_name)
                replaced_gk = True
        if replaced_gk and '#include "assets/objects/gameplay_keep/gameplay_keep.h"' not in tex_src:
            header_additions.insert(0, '#include "assets/objects/gameplay_keep/gameplay_keep.h"')
        if header_additions:
            tex_src = tex_src.replace(h_inc, h_inc + "\n\n" + "\n".join(header_additions), 1)

    validate_generated_dls(
        tex_src,
        os.path.basename(args.out_c),
        modified_dls=modified_dls,
        rewritten_lut_indices=rewritten_lut_indices,
    )
    os.makedirs(os.path.dirname(args.out_c), exist_ok=True)
    with open(args.out_c, "w", encoding="utf-8", newline="\n") as f:
        f.write(tex_src)

    summary = ", ".join(f"{k}={v}" for k, v in sorted(counts_by_conv.items())) or "none"
    tag = os.path.basename(args.in_c)
    print(f"mm4mb_opt[{tag}]: {summary} | saved {total_saved} B ({total_saved / 1024:.1f} KiB)")


if __name__ == "__main__":
    main()
