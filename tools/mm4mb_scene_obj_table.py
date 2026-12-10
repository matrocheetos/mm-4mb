#!/usr/bin/env python3
"""Generate per-scene worst-case room object ID lists for exact 4MB ObjectContext sizing."""

import argparse
import glob
import os
import re
import struct

FMT_BPP_NUM_DEN = {
    "rgba32": (4, 1),
    "rgba16": (2, 1),
    "ia16": (2, 1),
    "i8": (1, 1),
    "ia8": (1, 1),
    "ci8": (1, 1),
    "i4": (1, 2),
    "ia4": (1, 2),
    "ci4": (1, 2),
}


def estimate_object_size(obj_seg: str, objects_dir: str, cache: dict[str, int]) -> int:
    if obj_seg in cache:
        return cache[obj_seg]
    d = os.path.join(objects_dir, obj_seg)
    if not os.path.isdir(d):
        cache[obj_seg] = 0
        return 0

    total = 0
    for fn in os.listdir(d):
        p = os.path.join(d, fn)
        if fn.endswith(".png"):
            m = re.search(r"\.(rgba32|rgba16|ci8|ci4|ia16|ia8|ia4|i8|i4)\.png$", fn)
            if m:
                num, den = FMT_BPP_NUM_DEN[m.group(1)]
                try:
                    with open(p, "rb") as f:
                        hdr = f.read(24)
                    if len(hdr) >= 24 and hdr[:8] == b"\x89PNG\r\n\x1a\n" and hdr[12:16] == b"IHDR":
                        w, h = struct.unpack(">II", hdr[16:24])
                        total += (w * h * num) // den
                except OSError:
                    pass
        elif fn.endswith(".vtx.inc"):
            try:
                with open(p, "r", encoding="utf-8", errors="ignore") as f:
                    lines = sum(1 for ln in f if "VTX(" in ln or "{" in ln)
                total += lines * 16
            except OSError:
                pass
        elif fn.endswith(".bin"):
            try:
                total += os.path.getsize(p)
            except OSError:
                pass
        elif fn == f"{obj_seg}.c":
            try:
                with open(p, "r", encoding="utf-8", errors="ignore") as f:
                    txt = f.read()
                # Approximate DL + matrix/limb metadata size (~8 bytes per gs* command)
                total += len(re.findall(r"\bgs[A-Z]\w+\(", txt)) * 8
            except OSError:
                pass

    cache[obj_seg] = total
    return total


def parse_scenes(scene_table_path: str) -> list[tuple[str | None, str]]:
    scenes: list[tuple[str | None, str]] = []
    with open(scene_table_path, "r", encoding="utf-8") as f:
        for line in f:
            m = re.search(r"DEFINE_SCENE\(\s*(\w+)\s*,\s*(\w+)\s*,", line)
            if m:
                scenes.append((m.group(1), m.group(2)))
                continue
            m2 = re.search(r"DEFINE_SCENE_UNSET\(\s*(\w+)\s*\)", line)
            if m2:
                scenes.append((None, m2.group(1)))
    return scenes


def parse_objects(object_table_path: str) -> dict[str, tuple[int, str]]:
    objs: dict[str, tuple[int, str]] = {}
    idx = 0
    with open(object_table_path, "r", encoding="utf-8") as f:
        for line in f:
            m = re.search(r"DEFINE_OBJECT\(\s*(\w+)\s*,\s*(\w+)\s*\)", line)
            if m:
                objs[m.group(2)] = (idx, m.group(1))
                idx += 1
                continue
            if re.search(r"DEFINE_OBJECT_(?:EMPTY|UNSET)\(", line):
                idx += 1
    return objs


def parse_room_object_lists(
    room_path: str,
) -> tuple[list[str] | None, list[list[str]]]:
    with open(room_path, "r", encoding="utf-8", errors="ignore") as f:
        txt = f.read()

    # Map every s16 array -> list of OBJECT_* names
    arrays: dict[str, list[str]] = {}
    for m in re.finditer(r"s16\s+(\w+)\[\]\s*=\s*\{([^}]*)\};", txt):
        arrays[m.group(1)] = re.findall(r"\bOBJECT_[A-Za-z0-9_]+\b", m.group(2))

    # Map SceneCmd array name -> SceneCmd body
    cmds_map: dict[str, str] = {}
    for m in re.finditer(r"SceneCmd\s+(\w+)\[\]\s*=\s*\{([^}]*)\};", txt):
        cmds_map[m.group(1)] = m.group(2)

    layer0_objs: list[str] | None = None
    main_cmds = None
    for name, body in cmds_map.items():
        if name.endswith("Commands"):
            main_cmds = body
            break
    if main_cmds is not None:
        m_ol = re.search(r"SCENE_CMD_OBJECT_LIST\(\s*\d+\s*,\s*(\w+)\s*\)", main_cmds)
        if m_ol and m_ol.group(1) in arrays:
            layer0_objs = arrays[m_ol.group(1)]

    alt_lists: list[list[str]] = []
    alt_m = re.search(r"SceneCmd\*\s+\w+AlternateHeaders\w*\[\]\s*=\s*\{([^}]*)\};", txt)
    if alt_m:
        seen_names: set[str] = set()
        for hdr_name in re.findall(r"\b([A-Za-z0-9_]+)\b", alt_m.group(1)):
            if hdr_name == "NULL" or hdr_name in seen_names:
                continue
            seen_names.add(hdr_name)
            body = cmds_map.get(hdr_name)
            if body is None:
                continue
            m_ol = re.search(r"SCENE_CMD_OBJECT_LIST\(\s*\d+\s*,\s*(\w+)\s*\)", body)
            if m_ol and m_ol.group(1) in arrays:
                alt_lists.append(arrays[m_ol.group(1)])

    return layer0_objs, alt_lists


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--scene-table", required=True)
    parser.add_argument("--object-table", required=True)
    parser.add_argument("--scenes-dir", required=True)
    parser.add_argument("--objects-dir", required=True)
    parser.add_argument("--out", required=True)
    args = parser.parse_args()

    scenes = parse_scenes(args.scene_table)
    obj_info = parse_objects(args.object_table)
    size_cache: dict[str, int] = {}

    def list_est_size(obj_enums: list[str]) -> int:
        tot = 0
        for enum in obj_enums:
            info = obj_info.get(enum)
            if info is not None:
                tot += estimate_object_size(info[1], args.objects_dir, size_cache)
        return tot

    pool_ids: list[int] = []
    pool_map: dict[tuple[int, ...], tuple[int, int]] = {}

    def intern(obj_enums: list[str]) -> tuple[int, int]:
        ids = tuple(obj_info[e][0] for e in obj_enums if e in obj_info)
        if not ids:
            return (0, 0)
        if ids in pool_map:
            return pool_map[ids]
        off = len(pool_ids)
        pool_ids.extend(ids)
        span = (off, len(ids))
        pool_map[ids] = span
        return span

    layer0_spans: list[tuple[int, int]] = []
    alt_spans: list[tuple[int, int]] = []

    for seg_name, _scene_enum in scenes:
        if seg_name is None:
            layer0_spans.append((0, 0))
            alt_spans.append((0, 0))
            continue

        sc_dir = os.path.join(args.scenes_dir, seg_name)
        room_files = sorted(glob.glob(os.path.join(sc_dir, f"{seg_name}_room_*.c")))

        best_l0: list[str] = []
        best_l0_sz = -1
        best_alt: list[str] = []
        best_alt_sz = -1

        for rf in room_files:
            l0, alts = parse_room_object_lists(rf)
            if l0 is not None:
                sz = list_est_size(l0)
                if sz > best_l0_sz:
                    best_l0_sz = sz
                    best_l0 = l0
            # For alt headers, each room uses its alt list if present, else falls back to layer0
            candidates = alts if alts else ([l0] if l0 is not None else [])
            for cand in candidates:
                sz = list_est_size(cand)
                if sz > best_alt_sz:
                    best_alt_sz = sz
                    best_alt = cand

        if best_alt_sz < 0:
            best_alt = best_l0

        layer0_spans.append(intern(best_l0))
        alt_spans.append(intern(best_alt))

    if not pool_ids:
        pool_ids = [0]

    os.makedirs(os.path.dirname(args.out), exist_ok=True)
    with open(args.out, "w", encoding="utf-8", newline="\n") as f:
        f.write("/* Auto-generated by tools/mm4mb_scene_obj_table.py */\n\n")
        f.write("typedef struct {\n")
        f.write("    u16 offset;\n")
        f.write("    u8 count;\n")
        f.write("} Mm4mbSceneObjSpan;\n\n")
        f.write("static const u16 sMm4mbSceneObjIds[] = {\n")
        for i in range(0, len(pool_ids), 16):
            row = ", ".join(str(x) for x in pool_ids[i : i + 16])
            f.write(f"    {row},\n")
        f.write("};\n\n")

        f.write("static const Mm4mbSceneObjSpan sMm4mbSceneLayer0Objs[] = {\n")
        for idx, ((off, cnt), (seg, sc_enum)) in enumerate(zip(layer0_spans, scenes)):
            f.write(f"    {{ {off}, {cnt} }}, /* 0x{idx:02X} {sc_enum} */\n")
        f.write("};\n\n")

        f.write("static const Mm4mbSceneObjSpan sMm4mbSceneAltObjs[] = {\n")
        for idx, ((off, cnt), (seg, sc_enum)) in enumerate(zip(alt_spans, scenes)):
            f.write(f"    {{ {off}, {cnt} }}, /* 0x{idx:02X} {sc_enum} */\n")
        f.write("};\n")

    print(
        f"mm4mb_scene_obj_table: {len(scenes)} scenes, pool={len(pool_ids)} ids "
        f"({len(pool_ids) * 2 + len(scenes) * 8} B)"
    )


if __name__ == "__main__":
    main()
