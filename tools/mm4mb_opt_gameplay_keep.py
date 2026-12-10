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


def convert_rgba16_to_ci4(in_path: str, out_path: str) -> tuple[int, list[int]]:
    words = read_words(in_path)
    raw = b"".join(w.to_bytes(8, "big") for w in words)
    pixels: list[tuple[int, int, int, int]] = []
    counts: Counter[tuple[int, int, int]] = Counter()
    has_transparent = False
    for i in range(0, len(raw), 2):
        px = (raw[i] << 8) | raw[i + 1]
        r5 = (px >> 11) & 0x1F
        g5 = (px >> 6) & 0x1F
        b5 = (px >> 1) & 0x1F
        a1 = px & 1
        pixels.append((r5, g5, b5, a1))
        if a1 == 0:
            has_transparent = True
        else:
            counts[(r5, g5, b5)] += 1

    max_opaque = 15 if has_transparent else 16
    rgb_pal = median_cut_palette(counts, max_opaque)
    tlut = [0x0000] * 16
    start_idx = 1 if has_transparent else 0
    for idx, (r5, g5, b5) in enumerate(rgb_pal, start=start_idx):
        tlut[idx] = (r5 << 11) | (g5 << 6) | (b5 << 1) | 1

    cache: dict[tuple[int, int, int], int] = {}
    nibbles = bytearray(len(pixels))
    for i, (r5, g5, b5, a1) in enumerate(pixels):
        if a1 == 0:
            nibbles[i] = 0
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
        nibbles[i] = best_idx

    packed = bytearray(len(nibbles) // 2)
    for i in range(0, len(nibbles), 2):
        packed[i // 2] = (nibbles[i] << 4) | nibbles[i + 1]
    write_words(out_path, pack_bytes_to_u64(bytes(packed)))

    tlut_words = [
        (tlut[i] << 48) | (tlut[i + 1] << 32) | (tlut[i + 2] << 16) | tlut[i + 3]
        for i in range(0, 16, 4)
    ]
    return len(raw) - len(packed) - 32, tlut_words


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
                if not fn.endswith((".c", ".h")):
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


def make_gfx_rewriter(conversions: dict[str, tuple[str, str, list[int] | None]]):
    non_ci_load_prefixes = (
        "gsDPLoadTextureBlock(",
        "gsDPLoadTextureBlock_4b(",
        "gsDPLoadMultiBlock(",
        "gsDPLoadMultiBlock_4b(",
        "gsDPSetTextureImage(",
    )

    def rewrite_gfx_block(gm: re.Match) -> str:
        hdr, body, ftr = gm.groups()
        entries = split_top_level_calls(body)
        new_entries: list[str] = []
        lut_active = False
        changed = False

        for entry in entries:
            stripped = entry.strip()
            indent_match = re.match(r"^(\s*)", entry)
            indent = indent_match.group(1) if indent_match else "\n    "

            m_call = re.match(r"^(gsDP(?:LoadTextureBlock|LoadMultiBlock))\((.*)\)$", stripped, re.DOTALL)
            if m_call:
                macro = m_call.group(1)
                cargs = split_args(m_call.group(2))
                sym = cargs[0] if cargs else ""
                if sym in conversions:
                    kind, _, _ = conversions[sym]
                    changed = True
                    if kind in ("i8->i4", "ia8->ia4"):
                        if lut_active:
                            new_entries.append(f"{indent}gsDPSetTextureLUT(G_TT_NONE)")
                            lut_active = False
                        if macro == "gsDPLoadTextureBlock":
                            rem = ", ".join(cargs[:2] + cargs[3:])
                            new_entries.append(f"{indent}gsDPLoadTextureBlock_4b({rem})")
                        else:
                            rem = ", ".join(cargs[:4] + cargs[5:])
                            new_entries.append(f"{indent}gsDPLoadMultiBlock_4b({rem})")
                        continue
                    elif kind in ("ia16->ia8", "rgba32->rgba16"):
                        if lut_active:
                            new_entries.append(f"{indent}gsDPSetTextureLUT(G_TT_NONE)")
                            lut_active = False
                        siz_idx = 4 if macro == "gsDPLoadMultiBlock" else 2
                        cargs[siz_idx] = "G_IM_SIZ_8b" if kind == "ia16->ia8" else "G_IM_SIZ_16b"
                        new_entries.append(f"{indent}{macro}({', '.join(cargs)})")
                        continue
                    elif kind == "rgba16->ci4":
                        new_entries.append(f"{indent}gsDPSetTextureLUT(G_TT_RGBA16)")
                        new_entries.append(f"{indent}gsDPLoadTLUT_pal16(0, {sym}_tlut)")
                        rem = ", ".join([cargs[0], "G_IM_FMT_CI"] + cargs[3:])
                        new_entries.append(f"{indent}gsDPLoadTextureBlock_4b({rem})")
                        lut_active = True
                        continue

            if stripped.startswith("gsDPSetTextureLUT("):
                if "G_TT_NONE" in stripped:
                    lut_active = False
            elif lut_active and stripped.startswith(non_ci_load_prefixes):
                new_entries.append(f"{indent}gsDPSetTextureLUT(G_TT_NONE)")
                lut_active = False
            elif lut_active and (
                stripped.startswith("gsSPEndDisplayList(") or stripped.startswith("gsSPBranchList(")
            ):
                new_entries.append(f"{indent}gsDPSetTextureLUT(G_TT_NONE)")
                lut_active = False

            new_entries.append(entry)

        if not changed:
            return gm.group(0)
        return hdr + ",".join(new_entries) + ("," if body.rstrip().endswith(",") else "") + ftr

    return rewrite_gfx_block


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--in-c", required=True)
    parser.add_argument("--in-h", required=True)
    parser.add_argument("--build-dir", required=True)
    parser.add_argument("--out-c", required=True)
    parser.add_argument("--rel-dir", default="assets/objects/gameplay_keep")
    parser.add_argument("--header-name", default=None)
    parser.add_argument("--min-ci4-bytes", type=int, default=512)
    parser.add_argument("--dl-in-c", default=None)
    parser.add_argument("--dl-out-c", default=None)
    parser.add_argument("--tlut-header-out", default=None)
    parser.add_argument("--tlut-header-inc", default=None)
    parser.add_argument("--src-dir", default="src")
    parser.add_argument("--assets-dir", default="extracted/n64-us/assets")
    args = parser.parse_args()

    rel_dir = args.rel_dir.strip("/")
    header_name = args.header_name or os.path.basename(args.in_h)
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
    ext_refs = collect_external_refs(args.src_dir, args.assets_dir, skip_paths, candidate_syms)

    combined_texts = [tex_src, dl_src] if paired_mode else [tex_src]
    gfx_block_re = re.compile(r"(Gfx\s+\w+\[\]\s*=\s*\{)(.*?)(\n?\};)", re.DOTALL)

    has_multiblock_syms: set[str] = set()
    all_uses: dict[str, list[tuple[str, list[str]]]] = {}
    token_counts: Counter[str] = Counter()

    for blob in combined_texts:
        blob_no_inc = re.sub(r"^\s*#include\s+.*$", "", blob, flags=re.MULTILINE)
        token_counts.update(WORD_RE.findall(blob_no_inc))
        for gm in gfx_block_re.finditer(blob):
            body = gm.group(2)
            cmds: list[tuple[str, list[str]]] = []
            for entry in split_top_level_calls(body):
                stripped = entry.strip()
                cm = re.match(r"^(gs(?:DP|SP)\w+)\((.*)\)$", stripped, re.DOTALL)
                if cm:
                    cmds.append((cm.group(1), split_args(cm.group(2))))
            for idx_cmd, (cm_name, cm_args) in enumerate(cmds):
                if cm_name.startswith("gsDP") and cm_args and re.fullmatch(r"\w+", cm_args[0]):
                    all_uses.setdefault(cm_args[0], []).append((cm_name, cm_args))
                if cm_name == "gsDPLoadMultiBlock" and cm_args and re.fullmatch(r"\w+", cm_args[0]):
                    has_multiblock_syms.add(cm_args[0])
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

    conversions: dict[str, tuple[str, str, list[int] | None]] = {}
    total_saved = 0
    counts_by_conv: Counter[str] = Counter()

    for m in decl_matches:
        _full_decl, sym, inc_rel, fmt = m.groups()
        if sym in ext_refs:
            continue
        inc_path = os.path.join(args.build_dir, inc_rel)
        if not os.path.exists(inc_path):
            continue
        uses = all_uses.get(sym, [])
        if not uses:
            continue

        # Ensure symbol appears ONLY in its own array declaration + matched gsDP calls
        if token_counts[sym] != 1 + len(uses):
            continue

        if fmt in ("i8", "ia16", "ia8", "rgba32"):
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
        if not valid_dims:
            continue

        if fmt == "rgba16" and sym in has_multiblock_syms:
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
        else:
            continue

        total_saved += saved
        counts_by_conv[conversions[sym][0]] += 1

    tlut_storage = "" if paired_mode else "static "

    def replace_decl(m: re.Match) -> str:
        full_decl, sym, inc_rel, _fmt = m.groups()
        if sym not in conversions:
            return full_decl
        _kind, opt_rel, tlut_words = conversions[sym]
        new_decl = full_decl.replace(inc_rel, opt_rel)
        if tlut_words is not None:
            tlut_hex = ", ".join(f"0x{w:016X}" for w in tlut_words)
            tlut_def = f"{tlut_storage}u64 {sym}_tlut[4] = {{ {tlut_hex} }};\n\n"
            return tlut_def + new_decl
        return new_decl

    rewriter = make_gfx_rewriter(conversions)
    local_dir = os.path.dirname(args.in_c)

    tex_src = inc_re.sub(replace_decl, tex_src)
    tex_src = gfx_block_re.sub(rewriter, tex_src)
    tex_src = rewrite_local_includes(tex_src, local_dir, rel_dir)

    tlut_syms = [
        sym for sym, (_k, _opt, tw) in sorted(conversions.items()) if tw is not None
    ]
    h_inc = f'#include "{rel_dir}/{header_name}"'
    if paired_mode:
        tlut_hdr_inc = args.tlut_header_inc
        if args.tlut_header_out:
            os.makedirs(os.path.dirname(args.tlut_header_out), exist_ok=True)
            with open(args.tlut_header_out, "w", encoding="utf-8", newline="\n") as hf:
                hf.write("/* Auto-generated 4MB CI4 TLUT declarations */\n")
                for sym in tlut_syms:
                    hf.write(f"extern u64 {sym}_tlut[4];\n")
        if tlut_hdr_inc and tlut_syms:
            tex_src = tex_src.replace(h_inc, f'{h_inc}\n#include "{tlut_hdr_inc}"', 1)

        dl_src = gfx_block_re.sub(rewriter, dl_src)
        dl_src = rewrite_local_includes(dl_src, local_dir, rel_dir)
        if tlut_hdr_inc and tlut_syms:
            dl_src = dl_src.replace(h_inc, f'{h_inc}\n#include "{tlut_hdr_inc}"', 1)

        os.makedirs(os.path.dirname(args.dl_out_c), exist_ok=True)
        with open(args.dl_out_c, "w", encoding="utf-8", newline="\n") as df:
            df.write(dl_src)
    elif tlut_syms:
        tlut_fwd_decls = "\n".join(f"static u64 {sym}_tlut[4];" for sym in tlut_syms)
        tex_src = tex_src.replace(h_inc, f"{h_inc}\n\n{tlut_fwd_decls}", 1)

    os.makedirs(os.path.dirname(args.out_c), exist_ok=True)
    with open(args.out_c, "w", encoding="utf-8", newline="\n") as f:
        f.write(tex_src)

    summary = ", ".join(f"{k}={v}" for k, v in sorted(counts_by_conv.items())) or "none"
    tag = os.path.basename(args.in_c)
    print(f"mm4mb_opt[{tag}]: {summary} | saved {total_saved} B ({total_saved / 1024:.1f} KiB)")


if __name__ == "__main__":
    main()
