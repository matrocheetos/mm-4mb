# Building using Docker

Docker is the recommended way to build mm-4mb, especially on Windows. The image contains the whole toolchain
(Ubuntu 24.04, `mips-linux-gnu-gcc` 12.4, binutils 2.42, Python 3, `clang-format-19`), so nothing else
has to be installed on the host.

## Dependencies

You need [Docker](https://docs.docker.com/get-docker/) (Docker Desktop on Windows/macOS). Follow the instructions
for your operating system.

## 1. Clone the repository and add your ROM

> [!IMPORTANT]
> **Windows users:** the repository has to be checked out with LF line endings. Otherwise the shell scripts in
> `tools/` fail inside the Linux container (`bash\r: No such file or directory`). Disable CRLF conversion
> **before** cloning:
>
> ```powershell
> git config --global core.autocrlf false
> ```
>
> If you already cloned with CRLF, fix it from inside the repository:
>
> ```powershell
> git config core.autocrlf false
> git config core.eol lf
> git rm --cached -r -q .
> git reset --hard HEAD
> ```

```bash
git clone https://github.com/matrocheetos/mm-4mb.git
cd mm-4mb
```

Then place your own US 1.0 ROM at `baseroms/n64-us/baserom.z64`. See
[3. Prepare a base ROM](../README.md#3-prepare-a-base-rom).

## 2. Create the Docker image

From inside your local project, run:

```bash
docker build . -t mm
```

This builds an image named `mm`. To check that it was created, run `docker image ls` and look for `mm` under
the "REPOSITORY" column. You only need to rebuild the image if the `Dockerfile` changes.

## 3. Build the ROM

The project folder is mounted into the container, so the build output appears directly in your local
`build/` folder. Always pass `COMPILER=gcc NON_MATCHING=1 COMPARE=0`. Without these options, the upstream
defaults try to build a byte-matching vanilla ROM with IDO instead of the 4 MiB version.

**First build** (creates the Python venv, compiles the tools, extracts the assets from your ROM, then builds):

```bash
# Linux / macOS / WSL
docker run --rm --mount type=bind,source="$(pwd)",destination=/mm mm "make init -j8 COMPILER=gcc NON_MATCHING=1 COMPARE=0"
```

```powershell
# Windows PowerShell (quote the whole --mount value)
docker run --rm --mount "type=bind,source=$PWD,destination=/mm" mm "make init -j8 COMPILER=gcc NON_MATCHING=1 COMPARE=0"
```

**Later builds** (incremental). Include the `compress` target, otherwise `mm-n64-us-compressed.z64` is not
updated:

```powershell
# Release / test build -> build/n64-us/mm-n64-us-compressed.z64
docker run --rm --mount "type=bind,source=$PWD,destination=/mm" mm "make -j8 COMPILER=gcc NON_MATCHING=1 COMPARE=0 compress"

# Debug build (DWARF symbols + ISViewer logging) -> build/n64-us-debug/
docker run --rm --mount "type=bind,source=$PWD,destination=/mm" mm "make -j8 COMPILER=gcc NON_MATCHING=1 COMPARE=0 MM4MB_BUILD_PROFILE=debug compress"

# 8 MiB baseline (GCC, all 4 MiB features off) -> build/n64-us-8mb/
docker run --rm --mount "type=bind,source=$PWD,destination=/mm" mm "make -j8 COMPILER=gcc NON_MATCHING=1 COMPARE=0 MM4MB_BUILD_PROFILE=baseline8mb compress"
```

Replace `-j8` with the number of CPU threads you want to use. On Windows, even a build where nothing changed
can take 1–2 minutes, because Docker reads thousands of files through the NTFS bind mount.

> [!TIP]
> You can store the options in a local, git-ignored `.make_options.mk` file so you don't have to repeat them:
>
> ```make
> COMPILER := gcc
> NON_MATCHING := 1
> COMPARE := 0
> ```

> [!NOTE]
> The `Makefile` does not track `#include` dependencies of C files. After editing any header (`include/*.h`),
> delete `build/n64-us/src` (or the matching profile folder) before rebuilding. After changing a
> `tools/mm4mb_*.py` optimizer or its `MM4MB_OPT_FLAGS_*` options, delete the affected
> `build/n64-us/assets/{objects,scenes}/<name>` folder.

## 4. Interactive shell (optional)

To run other commands (formatting, `make clean`, and so on), start an interactive bash session:

```bash
docker run -it --rm --mount type=bind,source="$(pwd)",destination=/mm mm "/usr/bin/env bash"
```

- `-it` keeps STDIN open and allocates a pseudo-TTY.
- `--rm` removes the container automatically when it exits.
- `--mount type=bind,...` mounts your local project folder at `/mm` inside the container, so the image rarely
  needs to be rebuilt when the code changes.
