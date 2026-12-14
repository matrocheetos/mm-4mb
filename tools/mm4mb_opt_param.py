#!/usr/bin/env python3
"""Optimize standalone parameter_static HUD textures for mm-4mb.

Converts explicit 32-bit RGBA HUD icons to RGBA16 and explicit 16px-multiple-width
IA8 HUD textures (contiguous button/heart groups and standalone icons) to IA4,
emitting build/.../parameter_static_4mb.c without touching extracted/ files.
"""

import argparse
import os
import re
from collections import Counter

from mm4mb_opt_gameplay_keep import convert_ia8_to_ia4, convert_rgba32_to_rgba16


RGBA32_TO_RGBA16_SYMS = {
    "gCarrotIconTex",
    "gGoldSkulltulaCounterIconTex",
    "gBeaverRingIconTex",
    "gStrayFairyWoodfallIconTex",
    "gStrayFairySnowheadIconTex",
    "gStrayFairyGreatBayIconTex",
    "gStrayFairyStoneTowerIconTex",
}

IA8_TO_IA4_SYMS = {
    "gHeartEmptyTex",
    "gHeartQuarterTex",
    "gHeartHalfTex",
    "gHeartThreeQuarterTex",
    "gHeartFullTex",
    "gDefenseHeartEmptyTex",
    "gDefenseHeartQuarterTex",
    "gDefenseHeartHalfTex",
    "gDefenseHeartThreeQuarterTex",
    "gDefenseHeartFullTex",
    "gSmallKeyCounterIconTex",
    "gRupeeCounterIconTex",
    "gButtonBackgroundTex",
    "gEquippedItemOutlineTex",
    "gEmptyCLeftArrowTex",
    "gEmptyCDownArrowTex",
    "gEmptyCRightArrowTex",
    "gTimerClockIconTex",
    "gOcarinaATex",
    "gOcarinaCDownTex",
    "gOcarinaCRightTex",
    "gOcarinaCLeftTex",
    "gOcarinaCUpTex",
}


def main() -> int:
    parser = argparse.ArgumentParser(description="Optimize parameter_static for mm-4mb.")
    parser.add_argument("--in-c", required=True)
    parser.add_argument("--build-dir", required=True)
    parser.add_argument("--out-c", required=True)
    parser.add_argument("--rel-dir", default="assets/interface/parameter_static")
    args = parser.parse_args()

    with open(args.in_c, "r", encoding="utf-8") as f:
        src = f.read()

    rel_dir = args.rel_dir.strip("/")
    inc_re = re.compile(
        rf'(u64\s+(\w+)\[\]\s*=\s*\{{\s*\n?\s*#include\s+"{re.escape(rel_dir)}/([^"/]+\.(rgba32|ia8)\.inc\.c)"\s*\n?\s*\}};)'
    )

    total_saved = 0
    counts: Counter[str] = Counter()

    def repl(match: re.Match[str]) -> str:
        nonlocal total_saved
        full_decl, sym, inc_rel, fmt = match.groups()
        inc_path = os.path.join(args.build_dir, inc_rel)
        if not os.path.exists(inc_path):
            return full_decl

        if fmt == "rgba32" and sym in RGBA32_TO_RGBA16_SYMS:
            opt_rel = inc_rel.removesuffix(".rgba32.inc.c") + ".rgba16.opt.inc.c"
            saved = convert_rgba32_to_rgba16(inc_path, os.path.join(args.build_dir, opt_rel))
            total_saved += saved
            counts["rgba32->rgba16"] += 1
        elif fmt == "ia8" and sym in IA8_TO_IA4_SYMS:
            opt_rel = inc_rel.removesuffix(".ia8.inc.c") + ".ia4.opt.inc.c"
            saved = convert_ia8_to_ia4(inc_path, os.path.join(args.build_dir, opt_rel))
            total_saved += saved
            counts["ia8->ia4"] += 1
        else:
            return full_decl

        return f'u64 {sym}[] = {{\n#include "{rel_dir}/{opt_rel}"\n}};'

    out_src = inc_re.sub(repl, src)
    os.makedirs(os.path.dirname(args.out_c), exist_ok=True)
    with open(args.out_c, "w", encoding="utf-8", newline="\n") as f:
        f.write(out_src)

    summary = ", ".join(f"{k}={v}" for k, v in sorted(counts.items()))
    print(f"[mm4mb_opt_param] {os.path.basename(args.out_c)}: saved {total_saved} B ({total_saved / 1024.0:.1f} KiB) [{summary}]")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
