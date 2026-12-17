# mm-4mb — Majora's Mask on 4 MB of RAM (no Expansion Pak)

**mm-4mb** is a modification of the [zeldaret/mm](https://github.com/zeldaret/mm) decompilation of
***The Legend of Zelda: Majora's Mask*** (N64, US 1.0). Its goal is to make the game run **natively on a stock
Nintendo 64 with only the original 4 MiB of RDRAM (Jumper Pak)**, without the Expansion Pak.

```diff
- WORK IN PROGRESS -

The game boots and is playable in strict 4 MiB mode on low-level emulators (ares, Gopher64) and on
real hardware, but bugs found on real hardware are still being fixed. There is no official release
(.bps patch) yet. Expect bugs, and don't trust it with save files you care about.
```

## Motivation

The vanilla game refuses to boot without an Expansion Pak. I don't own one, and finding one at a reasonable
price is hard these days. Instead of buying more RAM, this project tries to make the game fit into the RAM
the console already has.

Two things made this realistic:

- **The zeldaret/mm decompilation** gives a complete, rebuildable C source base for the game.
- ***Ocarina of Time*** runs on the same engine family and was shipped by Nintendo for 4 MiB. Many of the
  memory-saving patterns it uses (documented by the [zeldaret/oot](https://github.com/zeldaret/oot) decompilation)
  can be carried over to *Majora's Mask*.

## Goals and rules

1. **Gameplay stays the same.** Physics, collision, enemy AI, NPCs, items, RNG, timers, the Bombers' Notebook
   schedule, minigames and puzzles must behave the same as the original. No NPC, item or interactive object is
   removed.
2. **Everything fits in `0x80000000`–`0x803FFFFF`.** Code, static data, heaps, framebuffers, Z-buffer and audio
   all fit in 4 MiB. Nothing is placed in Expansion Pak memory.
3. **Measure before cutting.** Every reduction is driven by the linker map and an in-game RAM/CPU telemetry HUD.
   Less invasive changes are always tried first.
4. **Clean-room only.** See the [legal section](#legal-disclaimer) below.

## What changes compared to the original game

The original game uses roughly 8 MiB. The savings come from the following changes, listed roughly from
least to most invasive:

| Area | Change |
| :--- | :--- |
| Memory map | Top of RAM moved from `0x80800000` to `0x80400000`, and the Expansion Pak check is bypassed. Color framebuffers and the Z-buffer are kept in different 1 MiB RDRAM banks to avoid page misses on real hardware. |
| Audio | Smaller audio heap (≈1,248 KiB → ≈282 KiB), using the *Ocarina of Time* approach: no large temporary sample cache, and samples are streamed by DMA. Sample rate and voices are kept. |
| Ocarina of Time patterns | Skybox textures are loaded on demand. The pause-menu background reuses the Z-buffer. The Lens of Truth draws directly with the Z-buffer instead of an extra buffer. The text box segment is loaded on demand. |
| Bombers' Notebook | Rendered at 320×240 instead of the high-resolution mode. All features are kept. |
| Motion blur | The fixed 150 KiB work buffer is gone. Blur uses a temporary buffer when there is free memory, and otherwise falls back to reusing the previous framebuffer. |
| Compiler | Built with **GCC 12.4** (`-Os`, with selective `-O2` on hot loops and `-Oz` on cold code) instead of IDO. Dead code is stripped. Only optimizations that keep behavior identical are used (`-mfix4300` is always on, and no unsafe float math). |
| CPU / RCP | Optimizations that keep behavior identical: cheaper early-outs in collision tests, `float`/`double` promotion cleanup, aligned 64-bit memory copies, removal of redundant RDP syncs, and similar. |
| Objects and rooms | Room objects are loaded on demand, and unused objects are freed. In heavy multi-room scenes only one room is loaded at a time, with a short fade at the door. |
| Assets | Some textures are converted to smaller formats at **build time** (for example `RGBA16`/`RGBA32` → `CI8`/`CI4`), and outdoor skyboxes use a smaller resolution. See [Asset optimization](#asset-optimization). |

**Known visual trade-offs.** Some reduced-format textures, the lower-resolution skybox (no blend between clear
and cloudy sky), the low-resolution Bombers' Notebook, and short fades between rooms in heavy scenes. None of
these change gameplay.

All 4 MiB features are switched by flags in [`include/mm4mb_config.h`](include/mm4mb_config.h)
(`MM_4MB_MODE`, `MM_4MB_SMALL_AUDIO_HEAP`, `MM_4MB_DYNAMIC_SKYBOX`, `MM_4MB_COMPACT_SKYBOX`, `MM_4MB_OOT_LENS`,
`MM_4MB_DEMAND_OBJECTS`, `MM_4MB_SINGLE_ROOM_LOAD`, `MM_4MB_MOTION_BLUR_MODE`, `MM_4MB_CPU_OPTS`, and others).

### Memory budget (static segments)

| Segment | Vanilla 8 MiB (IDO) | mm-4mb (GCC) |
| :--- | ---: | ---: |
| `code` | 1,421.0 KiB | 1,061.1 KiB |
| Audio heap | 1,248.0 KiB | 282.0 KiB |
| Framebuffers / Z-buffer | 2× color + Z + hi-res + work buffer | 2× color (bank 0) + Z (bank 3) |
| Free system heap | 4,086.8 KiB (8 MiB RAM) | 1,977.6 KiB (4 MiB RAM) |

### Telemetry HUD

Builds include a hidden RAM/CPU telemetry overlay. It is **off by default**. Press **L + R + D-Pad Up** during
gameplay to toggle it. It shows system heap, `THA`, `ObjectContext` and `ZeldaArena` usage, plus CPU/RSP/RDP frame
times.

## Legal disclaimer

> [!IMPORTANT]
> **No ROM, game assets or copyrighted game files are included or distributed by this repository.**

- **You must provide your own legally obtained copy** of *The Legend of Zelda: Majora's Mask* (N64, US 1.0).
  All textures, models, audio and other assets are **extracted locally from your own ROM** at build time. They
  are never committed to this repository.
- This repository contains **no** ROMs (`.z64`/`.n64`/`.v64`), extracted assets, disassembly output, compiled
  binaries or prebuilt patched ROMs. `extracted/`, `build/`, `expected/` and `baseroms/**/baserom.*` are
  excluded through `.gitignore`.
- **No leaked source code was used.** This project does not use, and its authors have not used, leaked
  Nintendo source code or SDKs ("gigaleak", leaked libultra, leaked N64 SDK, and similar). The only bases and
  references are:
  - the clean-room decompilation [zeldaret/mm](https://github.com/zeldaret/mm), which this repository is
    built on;
  - the clean-room decompilation [zeldaret/oot](https://github.com/zeldaret/oot), used as a reference for the
    4 MiB techniques of *Ocarina of Time*;
  - publicly available Nintendo 64 documentation (for example the developer manuals hosted at
    [ultra64.ca](https://ultra64.ca/resources/documentation/)) and community resources such as
    [n64brew.dev](https://n64brew.dev) and [n64.dev](https://n64.dev).
- Any future release will be distributed **only as a binary patch (`.bps`)** that you apply to your own
  ROM.
- This is an unofficial fan project. It is not affiliated with, endorsed by, or sponsored by Nintendo.
  *The Legend of Zelda*, *Majora's Mask* and *Nintendo 64* are trademarks of Nintendo. No commercial use is
  intended.

## Building

The build has three steps: extract the assets from your ROM, compile the decompiled C code with GCC, and apply
the 4 MiB asset optimizations automatically. **No Blender, Fast64 or other external asset tools are needed.**

### Option A: Docker (recommended, also on Windows)

See [docs/BUILDING_DOCKER.md](docs/BUILDING_DOCKER.md).

### Option B: Linux (native or WSL)

#### 1. Install build dependencies

The build needs a MIPS GCC cross compiler and binutils. Under Debian/Ubuntu (Ubuntu 24.04 is used by the Docker
image and ships GCC 12.4):

```bash
sudo apt update
sudo apt install git build-essential binutils-mips-linux-gnu gcc-mips-linux-gnu curl python3 python3-pip python3-venv libpng-dev libxml2-dev
```

#### 2. Clone the repository

```bash
git clone https://github.com/matrocheetos/mm-4mb.git
cd mm-4mb
```

> [!NOTE]
> If you are on Windows and clone outside WSL, disable CRLF conversion first
> (`git config --global core.autocrlf false`). Otherwise shell scripts break inside Linux.

#### 3. Prepare a base ROM

Place your copy of the **US 1.0** ROM at `baseroms/n64-us/baserom.z64` (`.n64` and `.v64` byte orders are also
accepted). Expected MD5 of the original compressed ROM: `2a0a8acb61538235bc1094d297fb6556`.

#### 4. Build the 4 MiB ROM

The upstream defaults (`COMPILER=ido`, `COMPARE=1`) build a byte-matching vanilla ROM, **not** the 4 MiB version.
Always pass the GCC options:

```bash
# First build: create the Python venv, compile tools, extract assets, then build
make init -j$(nproc) COMPILER=gcc NON_MATCHING=1 COMPARE=0

# Later builds
make -j$(nproc) COMPILER=gcc NON_MATCHING=1 COMPARE=0 compress
```

To avoid typing the options every time, create a local `.make_options.mk` file (it is git-ignored):

```make
COMPILER := gcc
NON_MATCHING := 1
COMPARE := 0
```

The resulting ROM is `build/n64-us/mm-n64-us-compressed.z64`. The checksum will **not** match the original game.
This is expected.

#### Build profiles

| Profile | Command option | Output | Use |
| :--- | :--- | :--- | :--- |
| Release (default) | `MM4MB_BUILD_PROFILE=release` | `build/n64-us/` | Real hardware, playtesting, benchmarks, patches |
| Debug | `MM4MB_BUILD_PROFILE=debug` | `build/n64-us-debug/` | DWARF symbols (`-g`) and ISViewer debug logging |
| 8 MiB baseline | `MM4MB_BUILD_PROFILE=baseline8mb` | `build/n64-us-8mb/` | Same GCC build with all 4 MiB features off, for comparison |

## Asset optimization

The ROM's assets are never edited by hand or committed. The pipeline is fully scripted and reproducible:

1. `make init` extracts the assets from **your** ROM into `extracted/` using the upstream tools (ZAPD, audio and
   text extractors).
2. When building with `COMPILER=gcc`, the `Makefile` runs the project's Python generators. They read the extracted
   C/texture files and write optimized `*_4mb.c` files and converted textures into `build/n64-us/assets/`. The
   original extracted files are left untouched.

| Script | What it does |
| :--- | :--- |
| [`tools/mm4mb_opt_gameplay_keep.py`](tools/mm4mb_opt_gameplay_keep.py) | Main texture optimizer for 105 objects/keeps (including `gameplay_keep`, `gameplay_field_keep` and Link's models) and four heavy scenes (`Z2_CLOCKTOWER`, `Z2_TOWN`, `Z2_30GYOSON`, `Z2_00KEIKOKU`). Converts textures to smaller formats (`RGBA16` → `CI8/CI4` and `CI8` → `CI4` with median-cut palette quantization, `IA16` → `IA8`, `I8` → `I4`, and palettes shared between related textures). It rewrites the display lists to match (TLUT state, `G_TT_*`, `gsDPPipeSync`) and skips textures used with detail/LOD texturing. A validator checks the generated display lists at build time. |
| [`tools/mm4mb_opt_skybox.py`](tools/mm4mb_opt_skybox.py) | Downsamples the outdoor skybox faces (`d2_fine_static`, `d2_cloud_static`) from 128×64/128×128 to 64×32/64×64 `CI8`. |
| [`tools/mm4mb_opt_param.py`](tools/mm4mb_opt_param.py) | Converts HUD textures in `parameter_static` (`IA8` → `IA4`, `RGBA32` → `RGBA16`). |
| [`tools/mm4mb_opt_mag.py`](tools/mm4mb_opt_mag.py) | Converts the title-screen logos (`object_mag`) from `RGBA32` to `CI8`. |
| [`tools/mm4mb_scene_obj_table.py`](tools/mm4mb_scene_obj_table.py) | Generates the scene→object table used by on-demand object loading. |

The scripts use only the Python standard library, so no extra packages are needed. The list of optimized
objects/scenes and the per-object options (`MM4MB_OPT_FLAGS_<name>`) are defined in the `Makefile`.

**Blender is not part of the build.** During development, Blender + Fast64 was used only to inspect scenes
visually. Every change that ends up in the ROM is produced by the scripts above, so anyone can build the ROM
from scratch with Docker or a Linux toolchain alone.

## Testing

Test with low-level emulators in 4 MiB mode:

- **[ares](https://ares-emu.net/)**: set `Nintendo64/ExpansionPak=false` (enabling `General/HomebrewMode=true`
  also turns on extra debug checks).
- **[Gopher64](https://github.com/gopher64/gopher64)**: `--disable-expansion-pak true`.
- **Real hardware**: an N64 with the **Jumper Pak** and a flashcart (for example SummerCart64 or EverDrive).
  Use FlashRAM as the save type.

High-level emulators (Project64 with HLE plugins, etc.) are not enough to validate this project.

## Credits

- **[ZeldaRET](https://zelda.deco.mp/) and all contributors to [zeldaret/mm](https://github.com/zeldaret/mm).**
  This project would not exist without their decompilation. The full upstream commit history is kept in this
  repository, so all original authorship is preserved.
- **Contributors to [zeldaret/oot](https://github.com/zeldaret/oot)**, whose work documents how *Ocarina of Time*
  fits in 4 MiB.
- The Nintendo 64 homebrew community ([n64brew.dev](https://n64brew.dev), [n64.dev](https://n64.dev)) and
  [Kaze Emanuar](https://www.youtube.com/@KazeN64) for public N64 optimization knowledge.
- Bundled third-party tools (ZAPD, asm-differ, asm-processor, etc.) keep their own licenses inside `tools/`.

Please don't ask the upstream ZeldaRET team for help with this fork. Problems with mm-4mb should be reported
in this repository's issue tracker.
