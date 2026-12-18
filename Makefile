# Build options can be changed by modifying the makefile or by building with 'make SETTING=value'.
# It is also possible to override the settings in Defaults in a file called .make_options.mk as 'SETTING=value'.

-include .make_options.mk

MAKEFLAGS += --no-builtin-rules

# Ensure the build fails if a piped command fails
SHELL = /usr/bin/env bash
.SHELLFLAGS = -o pipefail -c

# OS Detection
ifeq ($(OS),Windows_NT)
  DETECTED_OS = windows
  MAKE = make
  VENV_BIN_DIR = Scripts
  ICONV = iconv
else
  UNAME_S := $(shell uname -s)
  ifeq ($(UNAME_S),Linux)
    DETECTED_OS = linux
    MAKE = make
    VENV_BIN_DIR = bin
    ICONV = iconv
  endif
  ifeq ($(UNAME_S),Darwin)
    DETECTED_OS = macos
    MAKE = gmake
    VENV_BIN_DIR = bin
    # The default iconv on macOS has some differences from GNU iconv, so we use the Homebrew version instead
    ICONV = $(shell brew --prefix)/opt/libiconv/bin/iconv
  endif
endif


#### Defaults ####

# Target game version. Currently only the following versions are supported:
#   n64-jp-1.1 N64 Japan 1.1 (WIP)
#   n64-us     N64 USA (default)
VERSION ?= n64-us
MM4MB_BUILD_PROFILE ?= release
# If COMPARE is 1, check the output md5sum after building
COMPARE ?= 1
# If NON_MATCHING is 1, define the NON_MATCHING C flag when building
NON_MATCHING ?= 0
# If ORIG_COMPILER is 1, compile with QEMU_IRIX and the original compiler
ORIG_COMPILER ?= 0
# If COMPILER is "gcc", compile with GCC instead of IDO.
COMPILER ?= ido
# if WERROR is 1, pass -Werror to CC_CHECK, so warnings would be treated as errors
WERROR ?= 0
# Keep .mdebug section in build
KEEP_MDEBUG ?= 0
# Check code syntax with host compiler
RUN_CC_CHECK ?= 1
CC_CHECK_COMP ?= gcc
# Dump build object files
OBJDUMP_BUILD ?= 0
# Force asm processor to run on every file
ASM_PROC_FORCE ?= 0
# Number of threads to disassmble, extract, and compress with
N_THREADS ?= $(shell nproc)
# MIPS toolchain prefix
MIPS_BINUTILS_PREFIX ?= mips-linux-gnu-
# Python virtual environment
VENV ?= .venv
# Python interpreter
PYTHON ?= $(VENV)/$(VENV_BIN_DIR)/python3
# Emulator w/ flags
N64_EMULATOR ?=

#### Setup ####

# Ensure the map file being created using English localization
export LANG := C

CFLAGS :=
CPPFLAGS :=

# Version-specific settings
ifeq ($(VERSION),n64-jp-1.1)
  COMPARE := 0
  BUILD_CREATOR := zelda@srd44
  BUILD_DATE := 00-04-04
  BUILD_TIME := 09:34:16
else ifeq ($(VERSION),n64-us)
  BUILD_CREATOR := zelda@srd44
  BUILD_DATE := 00-07-31
  BUILD_TIME := 17:04:16
else
$(error Unsupported version $(VERSION))
endif

ifeq ($(COMPILER),gcc)
  CPPFLAGS += -DCOMPILER_GCC
  NON_MATCHING := 1
  RUN_CC_CHECK := 0
endif

ifneq ($(NON_MATCHING),0)
  CFLAGS += -DNON_MATCHING -DAVOID_UB
  CPPFLAGS += -DNON_MATCHING -DAVOID_UB
  COMPARE := 0
endif

PROJECT_DIR   := $(dir $(realpath $(firstword $(MAKEFILE_LIST))))

BASEROM_DIR      := baseroms/$(VERSION)
SHARED_ASSET_DIR := build/$(VERSION)
ifeq ($(MM4MB_BUILD_PROFILE),release)
  BUILD_DIR         := build/$(VERSION)
  ASSET_O_BUILD_DIR := $(BUILD_DIR)
  PROFILE_CFLAGS    :=
  PROFILE_DEFINES   :=
else ifeq ($(MM4MB_BUILD_PROFILE),debug)
  BUILD_DIR         := build/$(VERSION)-debug
  ASSET_O_BUILD_DIR := build/$(VERSION)
  PROFILE_CFLAGS    := -g
  PROFILE_DEFINES   := -DMM_4MB_DEBUG_LOG=1
else ifeq ($(MM4MB_BUILD_PROFILE),baseline8mb)
  BUILD_DIR         := build/$(VERSION)-8mb
  ASSET_O_BUILD_DIR := $(BUILD_DIR)
  PROFILE_CFLAGS    := -g
  PROFILE_DEFINES   := -DMM_4MB_MODE=0 -DMM_4MB_DEBUG_LOG=0
else
  $(error Unsupported MM4MB_BUILD_PROFILE $(MM4MB_BUILD_PROFILE))
endif
EXTRACTED_DIR    := extracted/$(VERSION)
EXPECTED_DIR     := expected/$(BUILD_DIR)

VERSION_MACRO := $(shell echo $(VERSION) | tr a-z-. A-Z__)
GAME_VERSION := -DMM_VERSION=$(VERSION_MACRO)


#### Tools ####
ifneq ($(shell type $(MIPS_BINUTILS_PREFIX)ld >/dev/null 2>/dev/null; echo $$?), 0)
  $(error Unable to find $(MIPS_BINUTILS_PREFIX)ld. Please install or build MIPS binutils, commonly mips-linux-gnu. (or set MIPS_BINUTILS_PREFIX if your MIPS binutils install uses another prefix))
endif

# Detect compiler and set variables appropriately.
ifeq ($(COMPILER),gcc)
  CC       := $(MIPS_BINUTILS_PREFIX)gcc
  CCAS     := $(CC) -x assembler-with-cpp
else ifeq ($(COMPILER),ido)
  CC       := tools/ido_recomp/$(DETECTED_OS)/7.1/cc
  CC_OLD   := tools/ido_recomp/$(DETECTED_OS)/5.3/cc
  CCAS     := $(CC_OLD)
else
$(error Unsupported compiler. Please use either ido or gcc as the COMPILER variable.)
endif

# if ORIG_COMPILER is 1, check that either QEMU_IRIX is set or qemu-irix package installed
ifeq ($(ORIG_COMPILER),1)
  ifndef QEMU_IRIX
    QEMU_IRIX := $(shell which qemu-irix)
    ifeq (, $(QEMU_IRIX))
      $(error Please install qemu-irix package or set QEMU_IRIX env var to the full qemu-irix binary path)
    endif
  endif
  CC        = $(QEMU_IRIX) -L tools/ido7.1_compiler tools/ido7.1_compiler/usr/bin/cc
  CC_OLD    = $(QEMU_IRIX) -L tools/ido5.3_compiler tools/ido5.3_compiler/usr/bin/cc
  CCAS      = $(CC_OLD)
endif

AS      := $(MIPS_BINUTILS_PREFIX)as
LD      := $(MIPS_BINUTILS_PREFIX)ld
NM      := $(MIPS_BINUTILS_PREFIX)nm
OBJCOPY := $(MIPS_BINUTILS_PREFIX)objcopy
OBJDUMP := $(MIPS_BINUTILS_PREFIX)objdump
STRIP   := $(MIPS_BINUTILS_PREFIX)strip

IINC := -Iinclude -Iinclude/libc -Isrc -I$(BUILD_DIR) -I$(SHARED_ASSET_DIR) -I. -I$(EXTRACTED_DIR)

ifeq ($(KEEP_MDEBUG),0)
  RM_MDEBUG = $(OBJCOPY) --remove-section .mdebug $@
else
  RM_MDEBUG = @:
endif

# Check code syntax with host compiler
CC_CHECK_WARNINGS := -Wall -Wextra -Wno-unknown-pragmas -Wno-unused-parameter -Wno-unused-variable -Wno-missing-braces -Wno-unused-but-set-variable -Wno-unused-label -Wno-sign-compare -Wno-tautological-compare
CC_CHECK_WARNINGS += -Werror=implicit-int -Werror=implicit-function-declaration -Werror=int-conversion -Werror=incompatible-pointer-types
# Have CC_CHECK pretend to be a MIPS compiler
MIPS_BUILTIN_DEFS := -DMIPSEB -D_MIPS_FPSET=16 -D_MIPS_ISA=2 -D_ABIO32=1 -D_MIPS_SIM=_ABIO32 -D_MIPS_SZINT=32 -D_MIPS_SZPTR=32
CC_CHECK_FLAGS    := -fno-builtin -fsyntax-only -funsigned-char -fdiagnostics-color -std=gnu89 -m32 -DNON_MATCHING -DAVOID_UB -DCC_CHECK=1

ifneq ($(WERROR), 0)
  CC_CHECK_WARNINGS += -Werror
endif

ifeq ($(RUN_CC_CHECK),0)
  CC_CHECK_COMP    := @:
endif

# The `cpp` command behaves differently on macOS (it behaves as if
# `-traditional-cpp` was passed) so we use `gcc -E` instead.
CPP           := gcc -E
CPPFLAGS      += -P -xc -fno-dollars-in-identifiers

MKLDSCRIPT    := tools/buildtools/mkldscript
MKDMADATA     := tools/buildtools/mkdmadata
ZAPD          := tools/ZAPD/ZAPD.out
FADO          := tools/fado/fado.elf
MAKEYAR       := $(PYTHON) tools/buildtools/makeyar.py
CHECKSUMMER   := $(PYTHON) tools/buildtools/checksummer.py
SHIFTJIS_CONV := $(PYTHON) tools/buildtools/shiftjis_conv.py

ASM_PROC       := $(PYTHON) tools/asm-processor/build.py
ASM_PROC_FLAGS := --input-enc=utf-8 --output-enc=euc-jp --convert-statics=global-with-filename --encode-cutscene-data-floats
ifneq ($(ASM_PROC_FORCE), 0)
  ASM_PROC_FLAGS += --force
endif

SCHC        := $(PYTHON) tools/buildtools/schc.py
SCHC_FLAGS  :=

# Audio tools
SAMPLECONV    := tools/audio/sampleconv/sampleconv
SBC           := tools/audio/sbc
SFC           := tools/audio/sfc
SFPATCH       := tools/audio/sfpatch
ATBLGEN       := tools/audio/atblgen
AFILE_SIZES   := tools/audio/afile_sizes
# We want linemarkers in sequence assembly files for better assembler error messages
SEQ_CPP       := $(CPP) -x assembler-with-cpp -fno-dollars-in-identifiers
SEQ_CPPFLAGS  := -D_LANGUAGE_ASEQ -DMML_VERSION=MML_VERSION_MM -I include -I include/audio -I include/tables/sfx -I $(SHARED_ASSET_DIR)/assets/audio/soundfonts

SBCFLAGS := --matching
SFCFLAGS := --matching

# Command to replace $(BUILD_DIR) in some files with the build path.
# We can't use the C preprocessor for this because it won't substitute inside string literals.
BUILD_DIR_REPLACE := sed -e 's|$$(BUILD_DIR)|$(SHARED_ASSET_DIR)|g'
ifeq ($(MM4MB_BUILD_PROFILE),debug)
  SPEC_BUILD_DIR_REPLACE := sed -e 's|$$(BUILD_DIR)/assets/|$(ASSET_O_BUILD_DIR)/assets/|g' -e 's|$$(BUILD_DIR)|$(BUILD_DIR)|g'
else
  SPEC_BUILD_DIR_REPLACE := sed -e 's|$$(BUILD_DIR)/assets/audio/|$(SHARED_ASSET_DIR)/assets/audio/|g' -e 's|$$(BUILD_DIR)|$(BUILD_DIR)|g'
endif

CPPFLAGS += $(GAME_VERSION)

GBI_DEFINES := -DF3DEX_GBI_2 -DF3DEX_GBI_PL -DGBI_DOWHILE

ifeq ($(COMPILER),gcc)
  # MIPS options
  CFLAGS           += -G 0 -march=vr4300 -mtune=vr4300 -mfix4300 -mabi=32 -mno-abicalls -mdivide-breaks
  # C dialect options
  CFLAGS           += -nostdinc -fno-PIC -fno-common -ffreestanding -fbuiltin -fno-builtin-sinf -fno-builtin-cosf -funsigned-char

  WARNINGS         := $(CC_CHECK_WARNINGS)
  ASFLAGS          := -march=vr4300 -32 -G0 -no-pad-sections
  CCASFLAGS        := $(GBI_DEFINES) -G 0 -nostdinc -march=vr4300 -mfix4300 -mabi=32 -mno-abicalls -fno-PIC -fno-common -Wa,-no-pad-sections
  COMMON_DEFINES   := $(GBI_DEFINES) $(GAME_VERSION)
  AS_DEFINES       := $(COMMON_DEFINES) -DMIPSEB -D_LANGUAGE_ASSEMBLY -D_ULTRA64
  C_DEFINES        := $(COMMON_DEFINES) -D_LANGUAGE_C
  ENDIAN           :=

  OPTFLAGS_COMMON  := -fipa-icf -fconserve-stack -fno-math-errno -ffast-math -ftrapping-math -fno-associative-math -fno-reciprocal-math
  OPTFLAGS         := -Os $(OPTFLAGS_COMMON)
  OPTFLAGS_O2      := -O2 -fconserve-stack -fno-math-errno -ffast-math -ftrapping-math -fno-associative-math -fno-reciprocal-math
  OPTFLAGS_OZ      := -Oz $(OPTFLAGS_COMMON)
  MIPS_VERSION     := -mips3
else
  CFLAGS           += -G 0 -non_shared -Xcpluscomm -nostdinc -Wab,-r4300_mul

  WARNINGS         := -fullwarn -verbose -woff 624,649,838,712,516,513,596,564,594,807,609
  ASFLAGS          := -march=vr4300 -32 -G0 -no-pad-sections
  CCASFLAGS        := $(GBI_DEFINES) -G 0 -non_shared -Xcpluscomm -nostdinc -Wab,-r4300_mul $(WARNINGS) -o32
  COMMON_DEFINES   := -D_MIPS_SZLONG=32 $(GBI_DEFINES) $(GAME_VERSION)
  AS_DEFINES       := $(COMMON_DEFINES) -DMIPSEB -D_LANGUAGE_ASSEMBLY -D_ULTRA64
  C_DEFINES        := $(COMMON_DEFINES) -D_LANGUAGE_C
  ENDIAN           := -EB

  OPTFLAGS         := -O2 -g3
  MIPS_VERSION     := -mips2
endif
ASOPTFLAGS := -O1

CFLAGS += $(PROFILE_CFLAGS)
CPPFLAGS += $(PROFILE_DEFINES)
C_DEFINES += $(PROFILE_DEFINES)

# Use relocations and abi fpr names in the dump
OBJDUMP_FLAGS := --disassemble --reloc --disassemble-zeroes -Mreg-names=32

ifneq ($(OBJDUMP_BUILD), 0)
  OBJDUMP_CMD = $(OBJDUMP) $(OBJDUMP_FLAGS) $@ > $(@:.o=.s)
  OBJCOPY_BIN = $(OBJCOPY) -O binary $@ $@.bin
else
  OBJDUMP_CMD = @:
  OBJCOPY_BIN = @:
endif

ifeq ($(shell getconf LONG_BIT), 32)
  # Work around memory allocation bug in QEMU
  export QEMU_GUEST_BASE := 1
endif


#### Files ####

# ROM image
ROM      := $(BUILD_DIR)/mm-$(VERSION).z64
ROMC     := $(ROM:.z64=-compressed.z64)
ELF      := $(ROM:.z64=.elf)
MAP      := $(ROM:.z64=.map)
LDSCRIPT := $(ROM:.z64=.ld)
# description of ROM segments
SPEC := spec/spec
SPEC_INCLUDES := $(wildcard spec/*.inc)

$(shell mkdir -p extracted)

ifeq ($(COMPILER),ido)
SRC_DIRS := $(shell find src -type d -not -path src/gcc_fix)
else
SRC_DIRS := $(shell find src -type d)
endif

RSP_DIRS := $(shell find rsp -type d)

ifneq ($(wildcard $(EXTRACTED_DIR)/assets/audio),)
  SAMPLE_EXTRACT_DIRS := $(shell find $(EXTRACTED_DIR)/assets/audio/samples -type d)
  SAMPLEBANK_EXTRACT_DIRS := $(shell find $(EXTRACTED_DIR)/assets/audio/samplebanks -type d)
  SOUNDFONT_EXTRACT_DIRS := $(shell find $(EXTRACTED_DIR)/assets/audio/soundfonts -type d)
  SEQUENCE_EXTRACT_DIRS := $(shell find $(EXTRACTED_DIR)/assets/audio/sequences -type d)
else
  SAMPLE_EXTRACT_DIRS :=
  SAMPLEBANK_EXTRACT_DIRS :=
  SOUNDFONT_EXTRACT_DIRS :=
  SEQUENCE_EXTRACT_DIRS :=
endif

ifneq ($(wildcard assets/audio/samples),)
  SAMPLE_DIRS := $(shell find assets/audio/samples -type d)
else
  SAMPLE_DIRS :=
endif

ifneq ($(wildcard assets/audio/samplebanks),)
  SAMPLEBANK_DIRS := $(shell find assets/audio/samplebanks -type d)
else
  SAMPLEBANK_DIRS :=
endif

ifneq ($(wildcard assets/audio/soundfonts),)
  SOUNDFONT_DIRS := $(shell find assets/audio/soundfonts -type d)
else
  SOUNDFONT_DIRS :=
endif

ifneq ($(wildcard assets/audio/sequences),)
  SEQUENCE_DIRS := $(shell find assets/audio/sequences -type d)
else
  SEQUENCE_DIRS :=
endif

SAMPLE_FILES         := $(foreach dir,$(SAMPLE_DIRS),$(wildcard $(dir)/*.wav))
SAMPLE_EXTRACT_FILES := $(foreach dir,$(SAMPLE_EXTRACT_DIRS),$(wildcard $(dir)/*.wav))
AIFC_FILES           := $(foreach f,$(SAMPLE_FILES),$(SHARED_ASSET_DIR)/$(f:.wav=.aifc)) $(foreach f,$(SAMPLE_EXTRACT_FILES:.wav=.aifc),$(f:$(EXTRACTED_DIR)/%=$(SHARED_ASSET_DIR)/%))
SAMPLE_BLOBS_IN      := $(foreach dir,$(SAMPLE_EXTRACT_DIRS),$(wildcard $(dir)/*.bin))
SAMPLE_BLOBS         := $(foreach f,$(SAMPLE_BLOBS_IN),$(f:$(EXTRACTED_DIR)/%=$(SHARED_ASSET_DIR)/%))

SAMPLEBANK_XMLS         := $(foreach dir,$(SAMPLEBANK_DIRS),$(wildcard $(dir)/*.xml))
SAMPLEBANK_EXTRACT_XMLS := $(foreach dir,$(SAMPLEBANK_EXTRACT_DIRS),$(wildcard $(dir)/*.xml))
SAMPLEBANK_BUILD_XMLS   := $(foreach f,$(SAMPLEBANK_XMLS),$(SHARED_ASSET_DIR)/$f) $(foreach f,$(SAMPLEBANK_EXTRACT_XMLS),$(f:$(EXTRACTED_DIR)/%=$(SHARED_ASSET_DIR)/%))
SAMPLEBANK_O_FILES      := $(foreach f,$(SAMPLEBANK_BUILD_XMLS),$(f:.xml=.o))
SAMPLEBANK_DEP_FILES    := $(foreach f,$(SAMPLEBANK_O_FILES),$(f:.o=.d))

SOUNDFONT_XMLS         := $(foreach dir,$(SOUNDFONT_DIRS),$(wildcard $(dir)/*.xml))
SOUNDFONT_EXTRACT_XMLS := $(foreach dir,$(SOUNDFONT_EXTRACT_DIRS),$(wildcard $(dir)/*.xml))
SOUNDFONT_BUILD_XMLS   := $(foreach f,$(SOUNDFONT_XMLS),$(SHARED_ASSET_DIR)/$f) $(foreach f,$(SOUNDFONT_EXTRACT_XMLS),$(f:$(EXTRACTED_DIR)/%=$(SHARED_ASSET_DIR)/%))
SOUNDFONT_O_FILES      := $(foreach f,$(SOUNDFONT_BUILD_XMLS),$(f:.xml=.o))
SOUNDFONT_HEADERS      := $(foreach f,$(SOUNDFONT_BUILD_XMLS),$(f:.xml=.h))
SOUNDFONT_DEP_FILES    := $(foreach f,$(SOUNDFONT_O_FILES),$(f:.o=.d))

SEQUENCE_FILES         := $(foreach dir,$(SEQUENCE_DIRS),$(wildcard $(dir)/*.seq))
SEQUENCE_EXTRACT_FILES := $(foreach dir,$(SEQUENCE_EXTRACT_DIRS),$(wildcard $(dir)/*.seq))
SEQUENCE_O_FILES       := $(foreach f,$(SEQUENCE_FILES),$(SHARED_ASSET_DIR)/$(f:.seq=.o)) $(foreach f,$(SEQUENCE_EXTRACT_FILES:.seq=.o),$(f:$(EXTRACTED_DIR)/%=$(SHARED_ASSET_DIR)/%))
SEQUENCE_DEP_FILES     := $(foreach f,$(SEQUENCE_O_FILES),$(f:.o=.d))

SEQUENCE_TABLE := include/tables/sequence_table.h

# create extracted directory
$(shell mkdir -p $(EXTRACTED_DIR))

ifneq ($(wildcard $(EXTRACTED_DIR)/assets),)
  ASSET_BIN_DIRS_EXTRACTED := $(shell find $(EXTRACTED_DIR)/assets -type d)
else
  ASSET_BIN_DIRS_EXTRACTED :=
endif
ASSET_BIN_DIRS_COMMITTED := $(shell find assets -type d -not -path "assets/xml*" -not -path "assets/audio*" -not -path assets/text)
ASSET_BIN_DIRS := $(ASSET_BIN_DIRS_EXTRACTED) $(ASSET_BIN_DIRS_COMMITTED)

ASSET_FILES_BIN_EXTRACTED := $(foreach dir,$(ASSET_BIN_DIRS_EXTRACTED),$(wildcard $(dir)/*.bin))
ASSET_FILES_BIN_COMMITTED := $(foreach dir,$(ASSET_BIN_DIRS_COMMITTED),$(wildcard $(dir)/*.bin))
ASSET_FILES_OUT := $(foreach f,$(ASSET_FILES_BIN_EXTRACTED:.bin=.bin.inc.c),$(f:$(EXTRACTED_DIR)/%=$(SHARED_ASSET_DIR)/%)) \
                   $(foreach f,$(ASSET_FILES_BIN_COMMITTED:.bin=.bin.inc.c),$(SHARED_ASSET_DIR)/$f)

TEXTURE_FILES_PNG_EXTRACTED := $(foreach dir,$(ASSET_BIN_DIRS_EXTRACTED),$(wildcard $(dir)/*.png))
TEXTURE_FILES_PNG_COMMITTED := $(foreach dir,$(ASSET_BIN_DIRS_COMMITTED),$(wildcard $(dir)/*.png))
TEXTURE_FILES_JPG_EXTRACTED := $(foreach dir,$(ASSET_BIN_DIRS_EXTRACTED),$(wildcard $(dir)/*.jpg))
TEXTURE_FILES_JPG_COMMITTED := $(foreach dir,$(ASSET_BIN_DIRS_COMMITTED),$(wildcard $(dir)/*.jpg))
TEXTURE_FILES_OUT := $(foreach f,$(TEXTURE_FILES_PNG_EXTRACTED:.png=.inc.c),$(f:$(EXTRACTED_DIR)/%=$(SHARED_ASSET_DIR)/%)) \
                     $(foreach f,$(TEXTURE_FILES_PNG_COMMITTED:.png=.inc.c),$(SHARED_ASSET_DIR)/$f) \
                     $(foreach f,$(TEXTURE_FILES_JPG_EXTRACTED:.jpg=.jpg.inc.c),$(f:$(EXTRACTED_DIR)/%=$(SHARED_ASSET_DIR)/%)) \
                     $(foreach f,$(TEXTURE_FILES_JPG_COMMITTED:.jpg=.jpg.inc.c),$(SHARED_ASSET_DIR)/$f)


# Find all .o files included in the spec
SPEC_O_FILES := $(shell $(CPP) $(CPPFLAGS) -I. $(SPEC) | $(SPEC_BUILD_DIR_REPLACE) | sed -n -E 's/^[ \t]*include[ \t]*"([a-zA-Z0-9/_.-]+\.o)"/\1/p')

# Split out reloc files
O_FILES := $(filter-out %_reloc.o,$(SPEC_O_FILES))
OVL_RELOC_FILES := $(filter %_reloc.o,$(SPEC_O_FILES))

SHIFTJIS_C_FILES := src/libultra/voice/voicecheckword.c src/audio/voice_external.c src/code/z_message.c src/code/z_message_nes.c
SHIFTJIS_O_FILES := $(foreach f,$(SHIFTJIS_C_FILES:.c=.o),$(BUILD_DIR)/$f)

SCHEDULE_FILES := $(foreach dir,$(SRC_DIRS),$(wildcard $(dir)/*.schl))
SCHEDULE_INC_FILES := $(foreach f,$(SCHEDULE_FILES:.schl=.schl.inc),$(BUILD_DIR)/$f)

LD_FINAL_FILES := $(foreach f,$(shell find linker_scripts/final/*.ld),$(BUILD_DIR)/$f)

# Automatic dependency files
# (Only asm_processor dependencies and reloc dependencies are handled for now)
DEP_FILES := $(O_FILES:.o=.asmproc.d) $(OVL_RELOC_FILES:.o=.d)

# Other directories that need to be created in the build directory
OTHER_DIRS := assets/text baserom dmadata $(shell find linker_scripts -type d)

# create build directories
$(shell mkdir -p $(foreach dir, \
                      $(RSP_DIRS) \
                      $(SRC_DIRS) \
                      $(OTHER_DIRS), \
                    $(BUILD_DIR)/$(dir)))
$(shell mkdir -p $(foreach bd,$(sort $(BUILD_DIR) $(SHARED_ASSET_DIR)), \
                    $(foreach dir, \
                      $(ASSET_BIN_DIRS) \
                      $(ASSET_BIN_DIRS_C_FILES) \
                      $(SAMPLE_DIRS) \
                      $(SAMPLEBANK_DIRS) \
                      $(SOUNDFONT_DIRS) \
                      $(SEQUENCE_DIRS) \
                      $(ASSET_BIN_DIRS_COMMITTED),\
                    $(bd)/$(dir))))
ifneq ($(wildcard $(EXTRACTED_DIR)/assets),)
$(shell mkdir -p $(foreach bd,$(sort $(BUILD_DIR) $(SHARED_ASSET_DIR)), \
                    $(foreach dir, \
                      $(SAMPLE_EXTRACT_DIRS) \
                      $(SAMPLEBANK_EXTRACT_DIRS) \
                      $(SOUNDFONT_EXTRACT_DIRS) \
                      $(SEQUENCE_EXTRACT_DIRS) \
                      $(ASSET_BIN_DIRS_EXTRACTED),\
                    $(dir:$(EXTRACTED_DIR)/%=$(bd)/%))))
endif

$(BUILD_DIR)/src/boot/build.o: C_DEFINES += -DBUILD_CREATOR="\"$(BUILD_CREATOR)\"" -DBUILD_DATE="\"$(BUILD_DATE)\"" -DBUILD_TIME="\"$(BUILD_TIME)\""

$(BUILD_DIR)/src/audio/lib/seqplayer.o: C_DEFINES += -DMML_VERSION=MML_VERSION_MM

# Command to patch certain object files after they are built
POSTPROCESS_OBJ := @:

ifeq ($(COMPILER),ido)

# directory flags
$(BUILD_DIR)/src/libultra/os/%.o: OPTFLAGS := -O1
$(BUILD_DIR)/src/libultra/voice/%.o: OPTFLAGS := -O2
$(BUILD_DIR)/src/libultra/io/%.o: OPTFLAGS := -O2
$(BUILD_DIR)/src/libultra/libc/%.o: OPTFLAGS := -O2
$(BUILD_DIR)/src/libultra/gu/%.o: OPTFLAGS := -O2
$(BUILD_DIR)/src/libultra/rmon/%.o: OPTFLAGS := -O2

$(BUILD_DIR)/src/libultra/libc/%.o: ASOPTFLAGS := -O2

$(BUILD_DIR)/src/boot/libu64/%.o: OPTFLAGS := -O2

$(BUILD_DIR)/src/boot/libc/%.o: OPTFLAGS := -O2
$(BUILD_DIR)/src/boot/libm/%.o: OPTFLAGS := -O2
$(BUILD_DIR)/src/boot/libc64/%.o: OPTFLAGS := -O2

$(BUILD_DIR)/src/code/%.o: ASOPTFLAGS := -O2

$(BUILD_DIR)/src/audio/%.o: OPTFLAGS := -O2

$(ASSET_O_BUILD_DIR)/assets/%.o: OPTFLAGS := -O1

# file flags
$(BUILD_DIR)/src/libultra/libc/ll.o: OPTFLAGS := -O1
$(BUILD_DIR)/src/libultra/libc/ll.o: MIPS_VERSION := -mips3 -32
$(BUILD_DIR)/src/libultra/libc/ll.o: POSTPROCESS_OBJ := $(PYTHON) tools/set_o32abi_bit.py

$(BUILD_DIR)/src/libultra/libc/llcvt.o: OPTFLAGS := -O1
$(BUILD_DIR)/src/libultra/libc/llcvt.o: MIPS_VERSION := -mips3 -32
$(BUILD_DIR)/src/libultra/libc/llcvt.o: POSTPROCESS_OBJ := $(PYTHON) tools/set_o32abi_bit.py

$(BUILD_DIR)/src/libultra/os/exceptasm.o: MIPS_VERSION := -mips3 -32
$(BUILD_DIR)/src/libultra/os/exceptasm.o: POSTPROCESS_OBJ := $(PYTHON) tools/set_o32abi_bit.py

$(BUILD_DIR)/src/boot/fault.o: CFLAGS += -trapuv
$(BUILD_DIR)/src/boot/fault_drawer.o: CFLAGS += -trapuv

$(BUILD_DIR)/src/code/jpegdecoder.o: CC := $(CC_OLD)
$(BUILD_DIR)/src/code/jpegdecoder.o: OPTFLAGS := -O2
$(BUILD_DIR)/src/code/jpegutils.o: CC := $(CC_OLD)
$(BUILD_DIR)/src/code/jpegutils.o: OPTFLAGS := -O2

$(BUILD_DIR)/src/code/osFlash.o: CC := ./tools/buildtools/preprocess.sh -v $(VERSION) -i $(ICONV) -- $(CC_OLD)
$(BUILD_DIR)/src/code/osFlash.o: OPTFLAGS := -g
$(BUILD_DIR)/src/code/osFlash.o: MIPS_VERSION := -mips1

# cc & asm-processor
$(BUILD_DIR)/src/libultra/%.o: CC := $(CC_OLD)

# For using asm_processor on some files:
#$(BUILD_DIR)/.../%.o: CC := $(PYTHON) $(ASM_PROC) $(ASM_PROC_FLAGS) $(CC) -- $(AS) $(ASFLAGS) --

ifeq ($(PERMUTER),)  # permuter + preprocess.sh misbehaves, permuter doesn't care about rodata diffs or bss ordering so just don't use it in that case
# Handle encoding (UTF-8 -> EUC-JP) and custom pragmas
$(BUILD_DIR)/src/%.o: CC := ./tools/buildtools/preprocess.sh -v $(VERSION) -i $(ICONV) -- $(CC)
endif

else
# Note that if adding additional assets directories for modding reasons these flags must also be used there
$(ASSET_O_BUILD_DIR)/assets/%.o: CFLAGS += -fno-zero-initialized-in-bss -fno-toplevel-reorder
$(BUILD_DIR)/src/%.o: CFLAGS += -fexec-charset=euc-jp
$(BUILD_DIR)/src/libultra/libc/ll.o: OPTFLAGS := -Ofast
$(BUILD_DIR)/src/overlays/%.o: CFLAGS += -fno-merge-constants -mno-explicit-relocs -mno-split-addresses
$(BUILD_DIR)/src/boot/%.o: CFLAGS += -ffunction-sections -fdata-sections -fmerge-all-constants
$(BUILD_DIR)/src/code/%.o: CFLAGS += -ffunction-sections -fdata-sections -fmerge-all-constants
$(BUILD_DIR)/src/audio/%.o: CFLAGS += -ffunction-sections -fdata-sections -fmerge-all-constants
# Audio tables rely on header and entries staying contiguous in .data (not GC'd by --gc-sections)
$(BUILD_DIR)/src/audio/tables/%.o: CFLAGS += -fno-data-sections -fno-toplevel-reorder
$(BUILD_DIR)/src/libultra/%.o: CFLAGS += -ffunction-sections -fdata-sections -fmerge-all-constants
$(BUILD_DIR)/src/gcc_fix/%.o: CFLAGS += -ffunction-sections -fdata-sections -fmerge-all-constants
# Selective -O2 for CPU hot paths (preserving IEEE division and VR4300 errata safety)
$(BUILD_DIR)/src/boot/yaz0.o: OPTFLAGS := $(OPTFLAGS_O2)
$(BUILD_DIR)/src/code/z_bgcheck.o: OPTFLAGS := $(OPTFLAGS_O2)
$(BUILD_DIR)/src/code/z_collision_check.o: OPTFLAGS := $(OPTFLAGS_O2)
$(BUILD_DIR)/src/code/z_skelanime.o: OPTFLAGS := $(OPTFLAGS_O2)
$(BUILD_DIR)/src/code/z_skin_matrix.o: OPTFLAGS := $(OPTFLAGS_O2)
$(BUILD_DIR)/src/code/sys_matrix.o: OPTFLAGS := $(OPTFLAGS_O2)
$(BUILD_DIR)/src/code/sys_math3d.o: OPTFLAGS := $(OPTFLAGS_O2)
$(BUILD_DIR)/src/code/z_lights.o: OPTFLAGS := $(OPTFLAGS_O2)
$(BUILD_DIR)/src/code/z_effect_soft_sprite.o: OPTFLAGS := $(OPTFLAGS_O2)
$(BUILD_DIR)/src/code/z_actor.o: OPTFLAGS := $(OPTFLAGS_O2)
$(BUILD_DIR)/src/libultra/os/%.o: OPTFLAGS := $(OPTFLAGS_O2)
$(BUILD_DIR)/src/overlays/actors/ovl_player_actor/%.o: OPTFLAGS := $(OPTFLAGS_O2)

# Selective -Oz for cold modules (menus, init, cutscenes, fault handler, SRAM, messages)
$(BUILD_DIR)/src/code/z_message%.o: OPTFLAGS := $(OPTFLAGS_OZ)
$(BUILD_DIR)/src/code/z_sram%.o: OPTFLAGS := $(OPTFLAGS_OZ)
$(BUILD_DIR)/src/code/z_demo%.o: OPTFLAGS := $(OPTFLAGS_OZ)
$(BUILD_DIR)/src/code/z_cutscene%.o: OPTFLAGS := $(OPTFLAGS_OZ)
$(BUILD_DIR)/src/code/z_play_hireso.o: OPTFLAGS := $(OPTFLAGS_OZ)
$(BUILD_DIR)/src/code/z_debug_mode.o: OPTFLAGS := $(OPTFLAGS_OZ)
$(BUILD_DIR)/src/code/z_construct.o: OPTFLAGS := $(OPTFLAGS_OZ)
$(BUILD_DIR)/src/boot/fault%.o: OPTFLAGS := $(OPTFLAGS_OZ)
$(BUILD_DIR)/src/overlays/gamestates/ovl_file_choose/%.o: OPTFLAGS := $(OPTFLAGS_OZ)
$(BUILD_DIR)/src/overlays/gamestates/ovl_title/%.o: OPTFLAGS := $(OPTFLAGS_OZ)
$(BUILD_DIR)/src/overlays/gamestates/ovl_opening/%.o: OPTFLAGS := $(OPTFLAGS_OZ)

# Temporary: Hardcoded pointers in assets (specifically object_dmask and object_osn)
$(ASSET_O_BUILD_DIR)/assets/%.o: WARNINGS += -Wno-error=int-conversion
endif

$(SHIFTJIS_O_FILES): CC_CHECK_WARNINGS += -Wno-multichar -Wno-type-limits -Wno-overflow

#### Main Targets ###

rom: $(ROM)
ifneq ($(COMPARE),0)
	@md5sum $(ROM)
	@md5sum -c $(BASEROM_DIR)/checksum.md5
endif

compress: $(ROMC)
ifneq ($(COMPARE),0)
	@md5sum $(ROMC)
	@md5sum -c $(BASEROM_DIR)/checksum-compressed.md5
endif


$(ROM): $(ELF)
	$(OBJCOPY) --gap-fill=0x00 -O binary $< $@
	$(CHECKSUMMER) $@

$(ROMC): $(ROM) $(ELF) $(BUILD_DIR)/dmadata/compress_ranges.txt
	$(PYTHON) tools/buildtools/compress.py --in $(ROM) --out $@ --dma-start `tools/buildtools/dmadata_start.sh $(NM) $(ELF)` --compress `cat $(BUILD_DIR)/dmadata/compress_ranges.txt` --threads $(N_THREADS)
	$(PYTHON) -m ipl3checksum sum --cic 6105 --update $@

$(ELF): $(TEXTURE_FILES_OUT) $(ASSET_FILES_OUT) $(O_FILES) $(OVL_RELOC_FILES) $(LDSCRIPT) $(LD_FINAL_FILES) \
        $(SAMPLEBANK_O_FILES) $(SOUNDFONT_O_FILES) $(SEQUENCE_O_FILES) \
        $(SHARED_ASSET_DIR)/assets/audio/sequence_font_table.o
	$(LD) -T $(LDSCRIPT) -T $(LD_FINAL_FILES) --no-check-sections --accept-unknown-input-arch --emit-relocs --gc-sections -Map $(MAP) -o $@

## Order-only prerequisites 
# These ensure e.g. the O_FILES are built before the OVL_RELOC_FILES.
# The intermediate phony targets avoid quadratically-many dependencies between the targets and prerequisites.

o_files: $(O_FILES)
$(OVL_RELOC_FILES): | o_files

asset_files: $(TEXTURE_FILES_OUT) $(ASSET_FILES_OUT)
$(O_FILES): | asset_files

schedule_inc_files: $(SCHEDULE_INC_FILES)
$(O_FILES): | schedule_inc_files

.PHONY: o_files asset_files schedule_inc_files


#### Main commands ####

## Cleaning ##
clean:
	$(RM) -r $(BUILD_DIR)

assetclean:
	$(RM) -r $(EXTRACTED_DIR)
	$(RM) -r $(SHARED_ASSET_DIR)/assets $(BUILD_DIR)/assets

distclean: assetclean clean
	$(MAKE) -C tools clean

venv:
	test -d $(VENV) || python3 -m venv $(VENV) || { rm -rf $(VENV); false; }
	$(PYTHON) -m pip install -U pip
	$(PYTHON) -m pip install -U -r requirements.txt

## Extraction step

setup:
	$(MAKE) -C tools
	$(PYTHON) tools/decompress_baserom.py -v $(VERSION)
	$(PYTHON) tools/extract_baserom.py $(BASEROM_DIR)/baserom-decompressed.z64 $(EXTRACTED_DIR)/baserom -v $(VERSION)
	$(PYTHON) tools/extract_incbins.py $(EXTRACTED_DIR)/baserom $(EXTRACTED_DIR)/incbin -v $(VERSION)
	$(PYTHON) tools/extract_yars.py $(EXTRACTED_DIR)/baserom -v $(VERSION)

assets:
ifeq ($(VERSION),n64-us)
	$(PYTHON) tools/extract_assets.py $(EXTRACTED_DIR)/baserom $(EXTRACTED_DIR)/assets -j$(N_THREADS) -Z Wno-hardcoded-pointer -v $(VERSION)
	$(PYTHON) tools/extract_text.py $(EXTRACTED_DIR)/baserom $(EXTRACTED_DIR)/text -v $(VERSION)
	$(PYTHON) tools/extract_audio.py -b $(EXTRACTED_DIR)/baserom -o $(EXTRACTED_DIR) -v $(VERSION) --read-xml
else
# For non US versions just extract from the US rom
	$(PYTHON) tools/extract_assets.py extracted/n64-us/baserom $(EXTRACTED_DIR)/assets -j$(N_THREADS) -Z Wno-hardcoded-pointer -v n64-us
	$(PYTHON) tools/extract_text.py extracted/n64-us/baserom $(EXTRACTED_DIR)/text -v n64-us
	$(PYTHON) tools/extract_audio.py -b extracted/n64-us/baserom -o $(EXTRACTED_DIR) -v n64-us --read-xml
endif


## Assembly generation
disasm:
	$(RM) -r $(EXTRACTED_DIR)/asm
	VERSION=$(VERSION) DISASM_BASEROM=$(BASEROM_DIR)/baserom-decompressed.z64 DISASM_DIR=$(EXTRACTED_DIR)/asm PYTHON=$(PYTHON) ./tools/disasm/do_disasm.sh

diff-init: rom
	$(RM) -r $(EXPECTED_DIR)
	mkdir -p $(EXPECTED_DIR)
ifneq ($(COMPARE),0)
# If we could compare the rom successfully just copy from build
	cp -r $(BUILD_DIR)/. $(EXPECTED_DIR)
else
	VERSION=$(VERSION) DISASM_DIR=$(EXTRACTED_DIR)/asm ASSEMBLE_DIR=$(EXPECTED_DIR) AS_CMD='$(AS) $(ASFLAGS) $(IINC)' LD=$(LD) ./tools/disasm/do_assemble.sh
endif

init: distclean
	$(MAKE) venv
	$(MAKE) setup
	$(MAKE) assets
	$(MAKE) disasm
	$(MAKE) all
	$(MAKE) diff-init

run: $(ROM)
ifeq ($(N64_EMULATOR),)
	$(error Emulator path not set. Set N64_EMULATOR in the Makefile, .make_options, or define it as an environment variable)
endif
	$(N64_EMULATOR) $<

.PHONY: all rom compress clean assetclean distclean assets disasm init venv setup run
.DEFAULT_GOAL := rom
all: rom compress


#### Various Recipes ####

$(BUILD_DIR)/%.ld: %.ld include/mm4mb_config.h
	$(CPP) $(CPPFLAGS) $(IINC) $< > $@

$(BUILD_DIR)/spec: $(SPEC) $(SPEC_INCLUDES) include/mm4mb_config.h
	$(CPP) $(CPPFLAGS) -I. $< | $(SPEC_BUILD_DIR_REPLACE) > $@

$(LDSCRIPT): $(BUILD_DIR)/spec
	$(MKLDSCRIPT) $< $@

$(BUILD_DIR)/dmadata/dmadata_table_spec.h $(BUILD_DIR)/dmadata/compress_ranges.txt &: $(BUILD_DIR)/spec
	$(MKDMADATA) $< $(BUILD_DIR)/dmadata/dmadata_table_spec.h $(BUILD_DIR)/dmadata/compress_ranges.txt

# Dependencies for files that may include the dmadata header automatically generated from the spec file
$(BUILD_DIR)/src/boot/z_std_dma.o: $(BUILD_DIR)/dmadata/dmadata_table_spec.h
$(BUILD_DIR)/src/dmadata/dmadata.o: $(BUILD_DIR)/dmadata/dmadata_table_spec.h

$(BUILD_DIR)/asm/%.o: asm/%.s
	$(AS) $(ASFLAGS) $(IINC) $(ENDIAN) $< -o $@

$(BUILD_DIR)/data/%.o: data/%.s
	$(AS) $(ASFLAGS) $(IINC) $(ENDIAN) $< -o $@

$(BUILD_DIR)/rsp/%.o: rsp/%.s
	$(AS) $(ASFLAGS) $(IINC) $(ENDIAN) $< -o $@

# Assemble the ROM header with GNU AS always
$(BUILD_DIR)/src/makerom/rom_header.o: src/makerom/rom_header.s
ifeq ($(COMPILER),ido)
	$(CPP) $(CPPFLAGS) $(MIPS_BUILTIN_DEFS) $(IINC) $< | $(AS) $(ASFLAGS) $(IINC) $(ENDIAN) -o $@
else
	$(CCAS) -c $(CCASFLAGS) $(IINC) $(MIPS_VERSION) $(ASOPTFLAGS) -o $@ $<
endif
	$(OBJDUMP_CMD)

$(BUILD_DIR)/src/makerom/ipl3.o: $(EXTRACTED_DIR)/incbin/ipl3
	$(OBJCOPY) -I binary -O elf32-big --rename-section .data=.text $< $@

$(BUILD_DIR)/src/audio/lib/stack.o: $(EXTRACTED_DIR)/incbin/aspMainStack
	$(OBJCOPY) -I binary -O elf32-big --add-symbol aspMainStack=.data:0,global $< $@

$(BUILD_DIR)/src/%.o: src/%.s
ifeq ($(COMPILER),ido)
	$(CCAS) -c $(CCASFLAGS) $(IINC) $(MIPS_VERSION) $(ASOPTFLAGS) -o $(@:.o=.tmp.o) $<
# IDO generates bad symbol tables, fix the symbol table with strip..
	$(STRIP) $(@:.o=.tmp.o) -N dummy-symbol-name
# but strip doesn't know about file-relative offsets in .mdebug and doesn't relocate them, ld will
# segfault unless .mdebug is removed
	$(OBJCOPY) --remove-section .mdebug $(@:.o=.tmp.o) $@
else
	$(CCAS) -c $(CCASFLAGS) $(IINC) $(MIPS_VERSION) $(ASOPTFLAGS) -o $@ $<
endif
	$(POSTPROCESS_OBJ) $@
	$(OBJDUMP_CMD)
	$(RM_MDEBUG)

$(ASSET_O_BUILD_DIR)/assets/text/%.o: assets/text/%.c
ifneq ($(COMPILER),gcc)
# Preprocess text with modern cpp for varargs macros
	$(CPP) -undef -D_LANGUAGE_C -D__sgi $(CPPFLAGS) $(IINC) $< -o $(@:.o=.c)
	$(CC) -c $(CFLAGS) $(IINC) $(WARNINGS) $(C_DEFINES) $(MIPS_VERSION) $(ENDIAN) $(OPTFLAGS) -o $@ $(@:.o=.c)
else
	$(CC) -c $(CFLAGS) $(IINC) $(WARNINGS) $(C_DEFINES) $(MIPS_VERSION) $(ENDIAN) $(OPTFLAGS) -o $@ $<
endif

$(ASSET_O_BUILD_DIR)/assets/%.o: assets/%.c
	$(CC) -c $(CFLAGS) $(IINC) $(WARNINGS) $(C_DEFINES) $(MIPS_VERSION) $(ENDIAN) $(OPTFLAGS) -o $@ $<
	$(OBJCOPY_BIN)
	$(RM_MDEBUG)

$(ASSET_O_BUILD_DIR)/assets/%.o: $(EXTRACTED_DIR)/assets/%.c
	$(CC) -c $(CFLAGS) $(IINC) $(WARNINGS) $(C_DEFINES) $(MIPS_VERSION) $(ENDIAN) $(OPTFLAGS) -o $@ $<
	$(OBJCOPY_BIN)
	$(RM_MDEBUG)

ifeq ($(COMPILER),gcc)
ifneq ($(MM4MB_BUILD_PROFILE),baseline8mb)
$(ASSET_O_BUILD_DIR)/assets/misc/skyboxes/d2_fine_static_4mb.c: $(EXTRACTED_DIR)/assets/misc/skyboxes/d2_fine_static.c $(SHARED_ASSET_DIR)/assets/misc/skyboxes/skybox_tlut.rgba16.inc.c $(filter $(SHARED_ASSET_DIR)/assets/misc/skyboxes/skybox_clear_%,$(TEXTURE_FILES_OUT)) tools/mm4mb_opt_skybox.py
	$(PYTHON) tools/mm4mb_opt_skybox.py --in-c $< --tlut $(SHARED_ASSET_DIR)/assets/misc/skyboxes/skybox_tlut.rgba16.inc.c --build-dir $(SHARED_ASSET_DIR)/assets/misc/skyboxes --out-c $@

$(ASSET_O_BUILD_DIR)/assets/misc/skyboxes/d2_fine_static.o: $(ASSET_O_BUILD_DIR)/assets/misc/skyboxes/d2_fine_static_4mb.c $(filter $(SHARED_ASSET_DIR)/assets/misc/skyboxes/%,$(TEXTURE_FILES_OUT))
	$(CC) -c $(CFLAGS) $(IINC) -I$(EXTRACTED_DIR)/assets/misc/skyboxes $(WARNINGS) $(C_DEFINES) $(MIPS_VERSION) $(ENDIAN) $(OPTFLAGS) -o $@ $<
	$(OBJCOPY_BIN)
	$(RM_MDEBUG)

$(ASSET_O_BUILD_DIR)/assets/misc/skyboxes/d2_cloud_static_4mb.c: $(EXTRACTED_DIR)/assets/misc/skyboxes/d2_cloud_static.c $(SHARED_ASSET_DIR)/assets/misc/skyboxes/skybox_tlut.rgba16.inc.c $(filter $(SHARED_ASSET_DIR)/assets/misc/skyboxes/skybox_cloudy_%,$(TEXTURE_FILES_OUT)) tools/mm4mb_opt_skybox.py
	$(PYTHON) tools/mm4mb_opt_skybox.py --in-c $< --tlut $(SHARED_ASSET_DIR)/assets/misc/skyboxes/skybox_tlut.rgba16.inc.c --build-dir $(SHARED_ASSET_DIR)/assets/misc/skyboxes --out-c $@

$(ASSET_O_BUILD_DIR)/assets/misc/skyboxes/d2_cloud_static.o: $(ASSET_O_BUILD_DIR)/assets/misc/skyboxes/d2_cloud_static_4mb.c $(filter $(SHARED_ASSET_DIR)/assets/misc/skyboxes/%,$(TEXTURE_FILES_OUT))
	$(CC) -c $(CFLAGS) $(IINC) -I$(EXTRACTED_DIR)/assets/misc/skyboxes $(WARNINGS) $(C_DEFINES) $(MIPS_VERSION) $(ENDIAN) $(OPTFLAGS) -o $@ $<
	$(OBJCOPY_BIN)
	$(RM_MDEBUG)

$(ASSET_O_BUILD_DIR)/assets/objects/object_mag/object_mag_4mb.c: $(EXTRACTED_DIR)/assets/objects/object_mag/object_mag.c $(SHARED_ASSET_DIR)/assets/objects/object_mag/title_screen_zelda_logo.rgba32.inc.c $(SHARED_ASSET_DIR)/assets/objects/object_mag/title_screen_majoras_mask.rgba32.inc.c tools/mm4mb_opt_mag.py
	$(PYTHON) tools/mm4mb_opt_mag.py --in-c $< --zelda-in $(SHARED_ASSET_DIR)/assets/objects/object_mag/title_screen_zelda_logo.rgba32.inc.c --mask-in $(SHARED_ASSET_DIR)/assets/objects/object_mag/title_screen_majoras_mask.rgba32.inc.c --zelda-out $(SHARED_ASSET_DIR)/assets/objects/object_mag/title_screen_zelda_logo.ci8tlut.inc.c --mask-out $(SHARED_ASSET_DIR)/assets/objects/object_mag/title_screen_majoras_mask.ci8tlut.inc.c --out-c $@

$(ASSET_O_BUILD_DIR)/assets/objects/object_mag/object_mag.o: $(ASSET_O_BUILD_DIR)/assets/objects/object_mag/object_mag_4mb.c $(filter $(SHARED_ASSET_DIR)/assets/objects/object_mag/%,$(TEXTURE_FILES_OUT))
	$(CC) -c $(CFLAGS) $(IINC) $(WARNINGS) $(C_DEFINES) $(MIPS_VERSION) $(ENDIAN) $(OPTFLAGS) -o $@ $<
	$(OBJCOPY_BIN)
	$(RM_MDEBUG)

$(ASSET_O_BUILD_DIR)/assets/interface/parameter_static/parameter_static_4mb.c: $(EXTRACTED_DIR)/assets/interface/parameter_static/parameter_static.c $(filter $(SHARED_ASSET_DIR)/assets/interface/parameter_static/%,$(TEXTURE_FILES_OUT)) tools/mm4mb_opt_param.py tools/mm4mb_opt_gameplay_keep.py
	$(PYTHON) tools/mm4mb_opt_param.py --in-c $< --build-dir $(SHARED_ASSET_DIR)/assets/interface/parameter_static --out-c $@ --rel-dir assets/interface/parameter_static

$(ASSET_O_BUILD_DIR)/assets/interface/parameter_static/parameter_static.o: $(ASSET_O_BUILD_DIR)/assets/interface/parameter_static/parameter_static_4mb.c $(filter $(SHARED_ASSET_DIR)/assets/interface/parameter_static/%,$(TEXTURE_FILES_OUT) $(ASSET_FILES_OUT))
	$(CC) -c $(CFLAGS) $(IINC) -I$(EXTRACTED_DIR)/assets/interface/parameter_static $(WARNINGS) $(C_DEFINES) $(MIPS_VERSION) $(ENDIAN) $(OPTFLAGS) -o $@ $<
	$(OBJCOPY_BIN)
	$(RM_MDEBUG)

MM4MB_OPT_FLAGS_gameplay_keep := --allow-ext-tlut gSignRectangularSideTex,gSignRectangularFrontTex,gSignPostWoodTex,gameplay_keep_Tex_052940,gameplay_keep_Tex_02CC30 --tlut-header-out $(ASSET_O_BUILD_DIR)/assets/objects/gameplay_keep/gameplay_keep_4mb_tluts.h --force-i4 gEffWaterRippleTex,gEffShockwaveTex,gameplay_keep_Tex_014570 --stub-unused gameplay_keep_Tex_029EF8,gameplay_keep_Tex_032310,gameplay_keep_Tex_0357B0,gameplay_keep_Tex_04F2C0,gameplay_keep_Tex_053140,gameplay_keep_Tex_0643D0,gameplay_keep_Tex_067BD0,gameplay_keep_Tex_0683D0,gameplay_keep_Tex_08D3E0,gRecoveryHeartTex,gBombTex,gArrowTex,gHeartContainerTex --seg-batch gEffEnemyDeathFlameDL:0x08000000:i8_to_i4:-:gEffEnemyDeathFlame1Tex,gEffEnemyDeathFlame2Tex,gEffEnemyDeathFlame3Tex,gEffEnemyDeathFlame4Tex,gEffEnemyDeathFlame5Tex,gEffEnemyDeathFlame6Tex,gEffEnemyDeathFlame7Tex,gEffEnemyDeathFlame8Tex,gEffEnemyDeathFlame9Tex,gEffEnemyDeathFlame10Tex --seg-batch gEffBombExplosion1DL,gEffBombExplosion2DL:0x08000000:ia16_to_ia8:-:gEffBombExplosion1Tex,gEffBombExplosion2Tex,gEffBombExplosion3Tex,gEffBombExplosion4Tex,gEffBombExplosion5Tex,gEffBombExplosion6Tex,gEffBombExplosion7Tex,gEffBombExplosion8Tex --seg-batch gEffWaterSplashDL:0x08000000:i8_to_i4:-:gEffWaterSplash1Tex,gEffWaterSplash2Tex,gEffWaterSplash3Tex,gEffWaterSplash4Tex,gEffWaterSplash5Tex,gEffWaterSplash6Tex,gEffWaterSplash7Tex,gEffWaterSplash8Tex --seg-batch gEffFireFootprintDL:0x08000000:ia8_to_ia4:-:gEffFireFootprint1Tex,gEffFireFootprint2Tex,gEffFireFootprint3Tex,gEffFireFootprint4Tex,gEffFireFootprint5Tex,gEffFireFootprint6Tex,gEffFireFootprint7Tex,gEffFireFootprint8Tex --seg-batch gEffStoneDL:0x08000000:ia8_to_ia4:-:gEffStone1Tex,gEffStone2Tex,gEffStone3Tex,gEffStone4Tex,gEffStone5Tex,gEffStone6Tex,gEffStone7Tex,gEffStone8Tex --seg-batch gItemDropDL:0x08000000:rgba16_to_ci8:-:gDropRecoveryHeartTex,gDropBombTex,gDropBombchuTex,gDropUnknownPouchTex,gDropHeartPieceTex,gDropKeySmallTex,gDropMagicSmallTex,gDropDekuNutTex,gDropDekuStickTex,gDropMagicLargeTex,gDropArrows1Tex,gDropArrows2Tex,gDropArrows3Tex
MM4MB_OPT_FLAGS_object_kanban := --extern-ci4 gSignRectangularSideTex,gSignRectangularFrontTex,gSignPostWoodTex --tlut-header-inc assets/objects/gameplay_keep/gameplay_keep_4mb_tluts.h
MM4MB_OPT_FLAGS_object_kusa := --extern-ci4 gameplay_keep_Tex_052940 --tlut-header-inc assets/objects/gameplay_keep/gameplay_keep_4mb_tluts.h
MM4MB_OPT_FLAGS_object_trap := --extern-ci4 gameplay_keep_Tex_02CC30 --tlut-header-inc assets/objects/gameplay_keep/gameplay_keep_4mb_tluts.h
MM4MB_OPT_FLAGS_object_zo := --extern-i4 gEffShockwaveTex
MM4MB_OPT_FLAGS_object_fish := --extern-i4 gEffShockwaveTex
MM4MB_OPT_FLAGS_object_link_child := --seg-batch gLinkHumanHeadDL:0x08000000:ci8_to_ci4:gLinkHumanSkinTLUT:gLinkHumanEyesOpenTex,gLinkHumanEyesHalfTex,gLinkHumanEyesClosedTex,gLinkHumanEyesRightTex,gLinkHumanEyesLeftTex,gLinkHumanEyesUpTex,gLinkHumanEyesDownTex,gLinkHumanEyesWincingTex --seg-batch gLinkHumanHeadDL:0x09000000:ci8_to_ci4:gLinkHumanMouthTLUT:gLinkHumanMouthClosedTex,gLinkHumanMouthHalfTex,gLinkHumanMouthOpenTex,gLinkHumanMouthSmileTex
MM4MB_OPT_FLAGS_object_link_zora := --seg-batch gLinkZoraHeadDL:0x08000000:ci8_to_ci4:gLinkZoraSkinTLUT:gLinkZoraEyesOpenTex,gLinkZoraEyesHalfTex,gLinkZoraEyesClosedTex,gLinkZoraEyesRightTex,gLinkZoraEyesLeftTex,gLinkZoraEyesUpTex,gLinkZoraEyesDownTex,gLinkZoraEyesWincingTex --seg-batch gLinkZoraHeadDL:0x09000000:ci8_to_ci4:gLinkZoraSkinTLUT:gLinkZoraMouthClosedTex,gLinkZoraMouthHalfTex,gLinkZoraMouthOpenTex,gLinkZoraMouthSmileTex
MM4MB_OPT_FLAGS_object_link_goron := --seg-batch gLinkGoronHeadDL:0x08000000:ci8_to_ci4:gLinkGoronSkinTLUT:gLinkGoronEyesOpenTex,gLinkGoronEyesHalfTex,gLinkGoronEyesClosedTex,gLinkGoronEyesSurprisedTex
MM4MB_OPT_FLAGS_object_dai := --seg-group 0x08000000:object_dai_Tex_0107B0,object_dai_Tex_010FB0,object_dai_Tex_0117B0,object_dai_Tex_011FB0,object_dai_Tex_0127B0
MM4MB_OPT_FLAGS_object_zog := --seg-group 0x08000000:object_zog_Tex_024750,object_zog_Tex_024F50,object_zog_Tex_025750 --seg-group 0x09000000:object_zog_Tex_025F50,object_zog_Tex_026750
MM4MB_OPT_FLAGS_object_bal := --seg-group 0x08000000:gTingleEyeOpenTex,gTingleEyeClosedTex
MM4MB_OPT_FLAGS_object_obj_tokeidai := --stub-unused gClockTowerUnusedBrickTex
MM4MB_OPT_FLAGS_object_ani := --seg-batch gAniHeadDL:0x08000000:ci8_to_ci4:gAniEyeTLUT:gAniOpenEyeTex,gAniClosingEyeTex,gAniClosedEyeTex
MM4MB_OPT_FLAGS_object_stk := --stub-unused gSkullKidUnusedMajorasMaskEyeTex,gSkullKidUnusedEye2Tex
MM4MB_OPT_FLAGS_object_um := --seg-batch object_um_DL_00E6A8:0x08000000:ci8_to_ci4:object_um_TLUT_0130D0:gUmCremiaEyeOpenTex,gUmCremiaEyeHalfTex,gUmCremiaEyeClosedTex,gUmCremiaEyeHappyTex,gUmCremiaEyeAngryTex,gUmCremiaEyeSadTex --seg-batch object_um_DL_00E6A8:0x09000000:ci8_to_ci4:object_um_TLUT_0130D0:gUmMouthNormalTex,gUmMouthHappyTex,gUmMouthFrownTex,gUmMouthHangingOpenTex
MM4MB_OPT_FLAGS_gameplay_field_keep := --allow-ext-tlut gameplay_field_keep_Tex_008A90 --tlut-header-out $(ASSET_O_BUILD_DIR)/assets/objects/gameplay_field_keep/gameplay_field_keep_4mb_tluts.h
MM4MB_OPT_FLAGS_object_wood02 := --extern-ci4 gameplay_field_keep_Tex_008A90 --tlut-header-inc assets/objects/gameplay_field_keep/gameplay_field_keep_4mb_tluts.h

define MM4MB_OPT_OBJ_RULE
$$(ASSET_O_BUILD_DIR)/assets/objects/$(1)/$(1)_4mb.c: $$(EXTRACTED_DIR)/assets/objects/$(1)/$(1).c $$(EXTRACTED_DIR)/assets/objects/$(1)/$(1).h $$(filter $$(SHARED_ASSET_DIR)/assets/objects/$(1)/%,$$(TEXTURE_FILES_OUT)) tools/mm4mb_opt_gameplay_keep.py
	$$(PYTHON) tools/mm4mb_opt_gameplay_keep.py --in-c $$< --in-h $$(EXTRACTED_DIR)/assets/objects/$(1)/$(1).h --build-dir $$(SHARED_ASSET_DIR)/assets/objects/$(1) --out-c $$@ --rel-dir assets/objects/$(1) $$(MM4MB_OPT_FLAGS_$(1))

$$(ASSET_O_BUILD_DIR)/assets/objects/$(1)/$(1).o: $$(ASSET_O_BUILD_DIR)/assets/objects/$(1)/$(1)_4mb.c $$(filter $$(SHARED_ASSET_DIR)/assets/objects/$(1)/%,$$(TEXTURE_FILES_OUT) $$(ASSET_FILES_OUT))
	$$(CC) -c $$(CFLAGS) $$(IINC) $$(WARNINGS) $$(C_DEFINES) $$(MIPS_VERSION) $$(ENDIAN) $$(OPTFLAGS) -o $$@ $$<
	$$(OBJCOPY_BIN)
	$$(RM_MDEBUG)
endef

$(ASSET_O_BUILD_DIR)/assets/objects/object_kanban/object_kanban_4mb.c: $(ASSET_O_BUILD_DIR)/assets/objects/gameplay_keep/gameplay_keep_4mb.c
$(ASSET_O_BUILD_DIR)/assets/objects/object_kusa/object_kusa_4mb.c: $(ASSET_O_BUILD_DIR)/assets/objects/gameplay_keep/gameplay_keep_4mb.c
$(ASSET_O_BUILD_DIR)/assets/objects/object_trap/object_trap_4mb.c: $(ASSET_O_BUILD_DIR)/assets/objects/gameplay_keep/gameplay_keep_4mb.c
$(ASSET_O_BUILD_DIR)/assets/objects/object_wood02/object_wood02_4mb.c: $(ASSET_O_BUILD_DIR)/assets/objects/gameplay_field_keep/gameplay_field_keep_4mb.c

$(foreach obj,gameplay_keep gameplay_field_keep object_link_child object_link_zora object_link_goron object_link_nuts object_link_boy object_obj_tokeidai object_dog object_fall object_test3 object_f53_obj object_daiku object_dnt object_mm object_sdn object_keikoku_demo object_stk2 object_osn object_box object_syokudai object_tokei_turret object_kibako object_lodmoon object_pst object_wdor01 object_wdor02 object_wdor03 object_wdor04 object_niw object_f52_obj object_cs object_tokei_step object_an1 object_dai object_in2 object_boj object_an2 object_toryo object_sth object_ka object_bal object_dmask object_zog object_mamenoki object_tsubo object_kumo30 object_dor01 object_rb object_lbfshot object_pr object_gi_shield_2 object_zo object_taru object_tanron4 object_gi_zoramask object_crow object_gs object_rr object_sek object_obj_yasi object_kanban object_kusa object_trap object_fish object_bombiwa object_ani object_um object_ikana_obj object_stk object_wood02 object_moonend object_kaizoku_obj object_al object_ha object_fsn object_snowman object_ma2 object_dt object_keikoku_obj object_dekubaba object_tsn object_and object_nb object_uch object_horse_link_child object_jso object_dnj object_ikn_demo object_dodongo object_bai object_thiefbird object_icefloe object_moonston object_ge1 object_yb object_slime object_bb object_rat object_bat object_oF1d_map object_ah object_firefly object_giant object_gi_reserve00 object_boss07 object_zov object_kamejima object_kgy object_hanareyama_obj object_water_effect object_snowwd object_gmo,$(eval $(call MM4MB_OPT_OBJ_RULE,$(obj))))

define MM4MB_OPT_SCENE_RULE
$$(ASSET_O_BUILD_DIR)/assets/scenes/$(1)/$(1)_4mb.c: $$(EXTRACTED_DIR)/assets/scenes/$(1)/$(1).c $$(EXTRACTED_DIR)/assets/scenes/$(1)/$(1).h $$(EXTRACTED_DIR)/assets/scenes/$(1)/$(1)_room_00.c $$(EXTRACTED_DIR)/assets/scenes/$(1)/$(1)_room_00.h $$(filter $$(SHARED_ASSET_DIR)/assets/scenes/$(1)/%,$$(TEXTURE_FILES_OUT)) tools/mm4mb_opt_gameplay_keep.py
	$$(PYTHON) tools/mm4mb_opt_gameplay_keep.py --in-c $$< --in-h $$(EXTRACTED_DIR)/assets/scenes/$(1)/$(1).h --build-dir $$(SHARED_ASSET_DIR)/assets/scenes/$(1) --out-c $$@ --rel-dir assets/scenes/$(1) --dl-in-c $$(EXTRACTED_DIR)/assets/scenes/$(1)/$(1)_room_00.c --dl-out-c $$(ASSET_O_BUILD_DIR)/assets/scenes/$(1)/$(1)_room_00_4mb.c --tlut-header-out $$(ASSET_O_BUILD_DIR)/assets/scenes/$(1)/$(1)_4mb_tluts.h --tlut-header-inc assets/scenes/$(1)/$(1)_4mb_tluts.h

$$(ASSET_O_BUILD_DIR)/assets/scenes/$(1)/$(1)_room_00_4mb.c: $$(ASSET_O_BUILD_DIR)/assets/scenes/$(1)/$(1)_4mb.c
	@touch $$@

$$(ASSET_O_BUILD_DIR)/assets/scenes/$(1)/$(1).o: $$(ASSET_O_BUILD_DIR)/assets/scenes/$(1)/$(1)_4mb.c $$(filter $$(SHARED_ASSET_DIR)/assets/scenes/$(1)/%,$$(TEXTURE_FILES_OUT) $$(ASSET_FILES_OUT))
	$$(CC) -c $$(CFLAGS) $$(IINC) $$(WARNINGS) $$(C_DEFINES) $$(MIPS_VERSION) $$(ENDIAN) $$(OPTFLAGS) -o $$@ $$<
	$$(OBJCOPY_BIN)
	$$(RM_MDEBUG)

$$(ASSET_O_BUILD_DIR)/assets/scenes/$(1)/$(1)_room_00.o: $$(ASSET_O_BUILD_DIR)/assets/scenes/$(1)/$(1)_room_00_4mb.c $$(filter $$(SHARED_ASSET_DIR)/assets/scenes/$(1)/%,$$(TEXTURE_FILES_OUT) $$(ASSET_FILES_OUT))
	$$(CC) -c $$(CFLAGS) $$(IINC) $$(WARNINGS) $$(C_DEFINES) $$(MIPS_VERSION) $$(ENDIAN) $$(OPTFLAGS) -o $$@ $$<
	$$(OBJCOPY_BIN)
	$$(RM_MDEBUG)
endef

$(foreach sc,Z2_CLOCKTOWER Z2_TOWN Z2_30GYOSON Z2_00KEIKOKU Z2_31MISAKI,$(eval $(call MM4MB_OPT_SCENE_RULE,$(sc))))

$(BUILD_DIR)/src/code/mm4mb_scene_obj_table.inc.c: include/tables/scene_table.h include/tables/object_table.h tools/mm4mb_scene_obj_table.py
	$(PYTHON) tools/mm4mb_scene_obj_table.py --scene-table include/tables/scene_table.h --object-table include/tables/object_table.h --scenes-dir $(EXTRACTED_DIR)/assets/scenes --objects-dir $(EXTRACTED_DIR)/assets/objects --out $@

$(BUILD_DIR)/src/code/z_scene.o: $(BUILD_DIR)/src/code/mm4mb_scene_obj_table.inc.c
endif
endif

$(ASSET_O_BUILD_DIR)/%.yar.o: $(ASSET_O_BUILD_DIR)/%.o
	$(MAKEYAR) $< $(@:.yar.o=.yar.bin) $(@:.yar.o=.symbols.o)
	$(OBJCOPY) -I binary -O elf32-big $(@:.yar.o=.yar.bin) $@

$(BUILD_DIR)/baserom/%.o: $(EXTRACTED_DIR)/baserom/%
	$(OBJCOPY) -I binary -O elf32-big $< $@

$(SHARED_ASSET_DIR)/assets/text/message_data.enc.h: assets/text/message_data.h assets/text/charmap.txt
	$(CPP) $(CPPFLAGS) -I$(EXTRACTED_DIR) $< | $(PYTHON) tools/text/msgenc.py --encoding nes --charmap assets/text/charmap.txt - $@

$(SHARED_ASSET_DIR)/assets/text/message_data_staff.enc.h: assets/text/message_data_staff.h assets/text/charmap.txt
	$(CPP) $(CPPFLAGS) -I$(EXTRACTED_DIR) $< | $(PYTHON) tools/text/msgenc.py --encoding credits --charmap assets/text/charmap.txt - $@

$(ASSET_O_BUILD_DIR)/assets/text/message_data_static.o: $(SHARED_ASSET_DIR)/assets/text/message_data.enc.h
$(ASSET_O_BUILD_DIR)/assets/text/staff_message_data_static.o: $(SHARED_ASSET_DIR)/assets/text/message_data_staff.enc.h
$(BUILD_DIR)/src/code/z_message.o: $(SHARED_ASSET_DIR)/assets/text/message_data.enc.h $(SHARED_ASSET_DIR)/assets/text/message_data_staff.enc.h

$(BUILD_DIR)/src/overlays/%_reloc.o: $(BUILD_DIR)/spec
	$(FADO) $$(tools/buildtools/reloc_prereq $< $(*F)) -n $(*F) -o $(@:.o=.s) -M $(@:.o=.d)
	$(AS) $(ASFLAGS) $(ENDIAN) $(IINC) $(@:.o=.s) -o $@

# Incremental link z_game_over data into rodata
$(BUILD_DIR)/src/code/z_game_over.o: src/code/z_game_over.c
	$(CC_CHECK_COMP) $(CC_CHECK_FLAGS) $(IINC) $(CC_CHECK_WARNINGS) $(C_DEFINES) $(MIPS_BUILTIN_DEFS) $<
	$(CC) -c $(CFLAGS) $(IINC) $(WARNINGS) $(C_DEFINES) $(MIPS_VERSION) $(ENDIAN) $(OPTFLAGS) -o $(@:.o=.tmp) $<
	$(LD) -r -T linker_scripts/data_with_rodata.ld $(@:.o=.tmp) -o $@
	@$(RM) $(@:.o=.tmp)
	$(OBJDUMP_CMD)
	$(RM_MDEBUG)

# Incremental link audio/session_init data into rodata
$(BUILD_DIR)/src/audio/session_init.o: src/audio/session_init.c $(SHARED_ASSET_DIR)/assets/audio/soundfont_sizes.h $(SHARED_ASSET_DIR)/assets/audio/sequence_sizes.h
	$(CC_CHECK_COMP) $(CC_CHECK_FLAGS) $(IINC) $(CC_CHECK_WARNINGS) $(C_DEFINES) $(MIPS_BUILTIN_DEFS) $<
	$(CC) -c $(CFLAGS) $(IINC) $(WARNINGS) $(C_DEFINES) $(MIPS_VERSION) $(ENDIAN) $(OPTFLAGS) -o $(@:.o=.tmp) $<
	$(LD) -r -T linker_scripts/data_with_rodata.ld $(@:.o=.tmp) -o $@
	@$(RM) $(@:.o=.tmp)
	$(OBJDUMP_CMD)
	$(RM_MDEBUG)

$(SHIFTJIS_O_FILES): $(BUILD_DIR)/src/%.o: src/%.c
	$(SHIFTJIS_CONV) -o $(@:.o=.enc.c) $<
	$(CC_CHECK_COMP) $(CC_CHECK_FLAGS) $(IINC) $(CC_CHECK_WARNINGS) $(C_DEFINES) $(MIPS_BUILTIN_DEFS) $(@:.o=.enc.c)
	$(CC) -c $(CFLAGS) $(IINC) $(WARNINGS) $(C_DEFINES) $(MIPS_VERSION) $(ENDIAN) $(OPTFLAGS) -o $@ $(@:.o=.enc.c)
	$(OBJDUMP_CMD)
	$(RM_MDEBUG)

$(BUILD_DIR)/%.o: %.c
	$(CC_CHECK_COMP) $(CC_CHECK_FLAGS) $(IINC) $(CC_CHECK_WARNINGS) $(C_DEFINES) $(MIPS_BUILTIN_DEFS) $<
	$(CC) -c $(CFLAGS) $(IINC) $(WARNINGS) $(C_DEFINES) $(MIPS_VERSION) $(ENDIAN) $(OPTFLAGS) -o $@ $<
	$(POSTPROCESS_OBJ) $@
	$(OBJDUMP_CMD)
	$(RM_MDEBUG)

# Build C files from assets

$(SHARED_ASSET_DIR)/assets/%.inc.c: assets/%.png
	$(ZAPD) btex -eh -tt $(subst .,,$(suffix $*)) -i $< -o $@

$(SHARED_ASSET_DIR)/assets/%.inc.c: $(EXTRACTED_DIR)/assets/%.png
	$(ZAPD) btex -eh -tt $(subst .,,$(suffix $*)) -i $< -o $@

$(SHARED_ASSET_DIR)/assets/%.bin.inc.c: assets/%.bin
	$(ZAPD) bblb -eh -i $< -o $@

$(SHARED_ASSET_DIR)/assets/%.bin.inc.c: $(EXTRACTED_DIR)/assets/%.bin
	$(ZAPD) bblb -eh -i $< -o $@

$(SHARED_ASSET_DIR)/assets/%.jpg.inc.c: assets/%.jpg
	$(ZAPD) bren -eh -i $< -o $@

$(BUILD_DIR)/%.schl.inc: %.schl
	$(SCHC) $(SCHC_FLAGS) -o $@ $<

# Audio

AUDIO_BUILD_DEBUG ?= 0
ifeq ($(AUDIO_BUILD_DEBUG),1)
  # for debugging only, make soundfonts depend on samplebanks so they can be linked against
  $(SHARED_ASSET_DIR)/assets/audio/soundfonts/%.o: $(SAMPLEBANK_O_FILES)
endif

# first build samples...

.PRECIOUS: $(SHARED_ASSET_DIR)/assets/audio/samples/%.aifc
.PRECIOUS: $(SHARED_ASSET_DIR)/assets/audio/samples/%.half.aifc

$(SHARED_ASSET_DIR)/assets/audio/samples/%.half.aifc: assets/audio/samples/%.half.wav
	$(SAMPLECONV) vadpcm-half $< $@

$(SHARED_ASSET_DIR)/assets/audio/samples/%.half.aifc: $(EXTRACTED_DIR)/assets/audio/samples/%.half.wav
	$(SAMPLECONV) vadpcm-half $< $@
ifeq ($(AUDIO_BUILD_DEBUG),1)
	@(cmp $(<D)/aifc/$(<F:.half.wav=.half.aifc) $@ && echo "$(<F) OK") || (mkdir -p NONMATCHINGS/$(<D) && cp $(<D)/aifc/$(<F:.half.wav=.half.aifc) NONMATCHINGS/$(<D)/$(<F:.half.wav=.half.aifc))
endif

$(SHARED_ASSET_DIR)/assets/audio/samples/%.aifc: assets/audio/samples/%.wav
	$(SAMPLECONV) vadpcm $< $@

$(SHARED_ASSET_DIR)/assets/audio/samples/%.aifc: $(EXTRACTED_DIR)/assets/audio/samples/%.wav
	$(SAMPLECONV) vadpcm $< $@
ifeq ($(AUDIO_BUILD_DEBUG),1)
	@(cmp $(<D)/aifc/$(<F:.wav=.aifc) $@ && echo "$(<F) OK") || (mkdir -p NONMATCHINGS/$(<D) && cp $(<D)/aifc/$(<F:.wav=.aifc) NONMATCHINGS/$(<D)/$(<F:.wav=.aifc))
endif

# then assemble the samplebanks...

$(SHARED_ASSET_DIR)/assets/audio/samples/%.bin: assets/audio/samples/%.bin
	cp $< $@

$(SHARED_ASSET_DIR)/assets/audio/samples/%.bin: $(EXTRACTED_DIR)/assets/audio/samples/%.bin
	cp $< $@

.PRECIOUS: $(SHARED_ASSET_DIR)/assets/audio/samplebanks/%.xml

$(SHARED_ASSET_DIR)/assets/audio/samplebanks/%.xml: assets/audio/samplebanks/%.xml
	cat $< | $(BUILD_DIR_REPLACE) > $@

$(SHARED_ASSET_DIR)/assets/audio/samplebanks/%.xml: $(EXTRACTED_DIR)/assets/audio/samplebanks/%.xml
	cat $< | $(BUILD_DIR_REPLACE) > $@

.PRECIOUS: $(SHARED_ASSET_DIR)/assets/audio/samplebanks/%.s
$(SHARED_ASSET_DIR)/assets/audio/samplebanks/%.s: $(SHARED_ASSET_DIR)/assets/audio/samplebanks/%.xml | $(AIFC_FILES) $(SAMPLE_BLOBS)
	$(SBC) $(SBCFLAGS) --makedepend $(@:.s=.d) $< $@

-include $(SAMPLEBANK_DEP_FILES)

$(SHARED_ASSET_DIR)/assets/audio/samplebanks/%.o: $(SHARED_ASSET_DIR)/assets/audio/samplebanks/%.s
	$(AS) $(ASFLAGS) $< -o $@
ifeq ($(AUDIO_BUILD_DEBUG),1)
	$(OBJCOPY) -O binary --only-section .rodata $@ $(@:.o=.bin)
	@cmp $(@:.o=.bin) $(patsubst $(SHARED_ASSET_DIR)/assets/audio/samplebanks/%,$(EXTRACTED_DIR)/baserom_audiotest/audiotable_files/%,$(@:.o=.bin)) && echo "$(<F) OK"
endif

# also assemble the soundfonts and generate the associated headers...

$(SHARED_ASSET_DIR)/assets/audio/soundfonts/%.xml: assets/audio/soundfonts/%.xml
	cat $< | $(BUILD_DIR_REPLACE) > $@

$(SHARED_ASSET_DIR)/assets/audio/soundfonts/%.xml: $(EXTRACTED_DIR)/assets/audio/soundfonts/%.xml
	cat $< | $(BUILD_DIR_REPLACE) > $@

.PRECIOUS: $(SHARED_ASSET_DIR)/assets/audio/soundfonts/%.c $(SHARED_ASSET_DIR)/assets/audio/soundfonts/%.h $(SHARED_ASSET_DIR)/assets/audio/soundfonts/%.name
$(SHARED_ASSET_DIR)/assets/audio/soundfonts/%.c $(SHARED_ASSET_DIR)/assets/audio/soundfonts/%.h $(SHARED_ASSET_DIR)/assets/audio/soundfonts/%.name: $(SHARED_ASSET_DIR)/assets/audio/soundfonts/%.xml | $(SAMPLEBANK_BUILD_XMLS) $(AIFC_FILES)
# This rule can be triggered for either the .c or .h file, so $@ may refer to either the .c or .h file. A simple
# substitution $(@:.c=.h) will fail ~50% of the time with -j. Instead, don't assume anything about the suffix of $@.
	$(SFC) $(SFCFLAGS)  --makedepend $(basename $@).d $< $(basename $@).c $(basename $@).h $(basename $@).name

-include $(SOUNDFONT_DEP_FILES)

$(SHARED_ASSET_DIR)/assets/audio/soundfonts/%.o: $(SHARED_ASSET_DIR)/assets/audio/soundfonts/%.c $(SHARED_ASSET_DIR)/assets/audio/soundfonts/%.name
# compile c to unlinked object
	$(CC) -c $(CFLAGS) $(IINC) $(WARNINGS) $(C_DEFINES) $(MIPS_VERSION) $(ENDIAN) $(OPTFLAGS) -I include/audio -o $(@:.o=.tmp) $<
# partial link
	$(LD) -r -T linker_scripts/soundfont.ld $(@:.o=.tmp) -o $(@:.o=.tmp2)
# patch defined symbols to be ABS symbols so that they remain file-relative offsets forever
	$(SFPATCH) $(@:.o=.tmp2) $(@:.o=.tmp2)
# write start and size symbols afterwards, filename != symbolic name so source symbolic name from the .name file written by sfc# also write a .note.name section containing the symbolic name of the soundfont
	$(OBJCOPY) --add-symbol $$(cat $(<:.c=.name) | tr -d '\0')_Start=.rodata:0,global --redefine-sym __LEN__=$$(cat $(<:.c=.name) | tr -d '\0')_Size --add-section .note.name=$(<:.c=.name) $(@:.o=.tmp2) $@
# cleanup temp files
	@$(RM) $(@:.o=.tmp) $(@:.o=.tmp2)
	$(RM_MDEBUG)
ifeq ($(AUDIO_BUILD_DEBUG),1)
	$(LD) $(foreach f,$(SAMPLEBANK_O_FILES),-R $f) -T linker_scripts/soundfont.ld $@ -o $(@:.o=.elf)
	$(OBJCOPY) -O binary -j.rodata $(@:.o=.elf) $(@:.o=.bin)
	@(cmp $(@:.o=.bin) $(patsubst $(SHARED_ASSET_DIR)/assets/audio/soundfonts/%,$(EXTRACTED_DIR)/baserom_audiotest/audiobank_files/%,$(@:.o=.bin)) && echo "$(<F) OK" || (mkdir -p NONMATCHINGS/soundfonts && cp $(@:.o=.bin) NONMATCHINGS/soundfonts/$(@F:.o=.bin)))
endif

# then assemble the sequences...

$(SHARED_ASSET_DIR)/assets/audio/sequences/%.o: assets/audio/sequences/%.seq include/audio/aseq.h $(SEQUENCE_TABLE) | $(SOUNDFONT_HEADERS)
	$(SEQ_CPP) $(SEQ_CPPFLAGS) $< -o $(@:.o=.s) -MMD -MT $@
	$(AS) $(ASFLAGS) -I $(SHARED_ASSET_DIR)/assets/audio/soundfonts -I include/audio -I $(dir $<) $(@:.o=.s) -o $@

$(SHARED_ASSET_DIR)/assets/audio/sequences/%.o: $(EXTRACTED_DIR)/assets/audio/sequences/%.seq include/audio/aseq.h $(SEQUENCE_TABLE) | $(SOUNDFONT_HEADERS)
	$(SEQ_CPP) $(SEQ_CPPFLAGS) $< -o $(@:.o=.s) -MMD -MT $@
	$(AS) $(ASFLAGS) -I $(SHARED_ASSET_DIR)/assets/audio/soundfonts -I include/audio -I $(dir $<) $(@:.o=.s) -o $@
ifeq ($(AUDIO_BUILD_DEBUG),1)
	$(OBJCOPY) -O binary -j.data $@ $(@:.o=.aseq)
	@(cmp $(@:.o=.aseq) $(patsubst $(SHARED_ASSET_DIR)/assets/audio/sequences/%,$(EXTRACTED_DIR)/baserom_audiotest/audioseq_files/%,$(@:.o=.aseq)) && echo "$(<F) OK" || (mkdir -p NONMATCHINGS/sequences && cp $(@:.o=.aseq) NONMATCHINGS/sequences/$(@F:.o=.aseq)))
endif

-include $(SEQUENCE_DEP_FILES)

# put together the tables

$(SHARED_ASSET_DIR)/assets/audio/samplebank_table.h: $(SAMPLEBANK_BUILD_XMLS)
	$(ATBLGEN) --banks $@ $^

$(SHARED_ASSET_DIR)/assets/audio/soundfont_table.h: $(SOUNDFONT_BUILD_XMLS) $(SAMPLEBANK_BUILD_XMLS)
	$(ATBLGEN) --fonts $@ $(SOUNDFONT_BUILD_XMLS)

SEQ_ORDER_DEFS := -DDEFINE_SEQUENCE_PTR\(name,seqId,_2,_3,_4\)=*\(name,seqId\) \
                  -DDEFINE_SEQUENCE\(name,seqId,_2,_3,_4\)=\(name,seqId\)
$(SHARED_ASSET_DIR)/assets/audio/sequence_order.in: $(SEQUENCE_TABLE)
	$(CPP) $(CPPFLAGS) $< $(SEQ_ORDER_DEFS) -o $@

$(SHARED_ASSET_DIR)/assets/audio/sequence_font_table.s: $(SHARED_ASSET_DIR)/assets/audio/sequence_order.in $(SEQUENCE_O_FILES)
	$(ATBLGEN) --sequences $@ $^

# build the tables into objects, move data -> rodata

$(BUILD_DIR)/src/audio/tables/samplebank_table.o: src/audio/tables/samplebank_table.c $(SHARED_ASSET_DIR)/assets/audio/samplebank_table.h
$(BUILD_DIR)/src/audio/tables/soundfont_table.o: src/audio/tables/soundfont_table.c $(SHARED_ASSET_DIR)/assets/audio/soundfont_table.h $(SOUNDFONT_HEADERS)
$(BUILD_DIR)/src/audio/tables/sequence_table.o: src/audio/tables/sequence_table.c $(SEQUENCE_TABLE)

$(BUILD_DIR)/src/audio/tables/sequence_table.o: CFLAGS += -I include/tables

$(BUILD_DIR)/src/audio/tables/%.o: src/audio/tables/%.c
	$(CC_CHECK_COMP) $(CC_CHECK_FLAGS) $(IINC) $(CC_CHECK_WARNINGS) $(C_DEFINES) $(MIPS_BUILTIN_DEFS) -o $(@:.o=.tmp) $<
	$(CC) -c $(CFLAGS) $(IINC) $(WARNINGS) $(C_DEFINES) $(MIPS_VERSION) $(ENDIAN) $(OPTFLAGS) -o $(@:.o=.tmp) $<
	$(LD) -r -T linker_scripts/data_with_rodata.ld $(@:.o=.tmp) -o $@
	@$(RM) $(@:.o=.tmp)
	$(RM_MDEBUG)

$(SHARED_ASSET_DIR)/assets/audio/sequence_font_table.o: $(SHARED_ASSET_DIR)/assets/audio/sequence_font_table.s
	$(AS) $(ASFLAGS) $< -o $@

# make headers with file sizes and amounts

$(SHARED_ASSET_DIR)/assets/audio/soundfont_sizes.h: $(SOUNDFONT_O_FILES)
	$(AFILE_SIZES) $@ NUM_SOUNDFONTS SOUNDFONT_SIZES .rodata $^

$(SHARED_ASSET_DIR)/assets/audio/sequence_sizes.h: $(SEQUENCE_O_FILES)
	$(AFILE_SIZES) $@ NUM_SEQUENCES SEQUENCE_SIZES .data $^

-include $(DEP_FILES)

# Print target for debugging
print-% : ; $(info $* is a $(flavor $*) variable set to [$($*)]) @true
