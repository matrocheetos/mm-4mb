#include "global.h"
#include "mm4mb_config.h"

#undef osSyncPrintf

#if MM_4MB_DEBUG_LOG
#include "libc64/sprintf.h"

char gMm4mbDbgRing[4096];
u32 gMm4mbDbgRingPos = 0;

static void MM4MB_ISViewerWrite(const char* str, s32 len) {
    s32 i;
    s32 offset = 0;

    if ((str == NULL) || (len <= 0)) {
        return;
    }

    for (i = 0; i < len; i++) {
        gMm4mbDbgRing[gMm4mbDbgRingPos] = str[i];
        gMm4mbDbgRingPos = (gMm4mbDbgRingPos + 1) & (sizeof(gMm4mbDbgRing) - 1);
    }
    gMm4mbDbgRing[gMm4mbDbgRingPos] = '\0';

    while (offset < len) {
        s32 chunkLen = len - offset;
        s32 spin;

        if (chunkLen > 256) {
            chunkLen = 256;
        }

        for (spin = 0; spin < 2000 && (IO_READ(PI_STATUS_REG) & (PI_STATUS_DMA_BUSY | PI_STATUS_IO_BUSY)); spin++) {}

        for (i = 0; i < chunkLen; i += 4) {
            u32 word = 0;
            s32 b;

            for (b = 0; b < 4; b++) {
                word <<= 8;
                if (i + b < chunkLen) {
                    word |= (u8)str[offset + i + b];
                }
            }
            IO_WRITE(PHYS_TO_K1(0x13FF0020 + i), word);
        }
        IO_WRITE(PHYS_TO_K1(0x13FF0014), chunkLen);

        offset += chunkLen;
    }
}

void MM4MB_DebugLog(const char* fmt, ...) {
    char buf[256];
    va_list args;
    s32 len;

    va_start(args, fmt);
    len = vsprintf(buf, fmt, args);
    va_end(args);

    if (len > 0) {
        if (len >= (s32)sizeof(buf)) {
            len = (s32)sizeof(buf) - 1;
        }
        MM4MB_ISViewerWrite(buf, len);
    }
}
#endif

void osSyncPrintfUnused(const char* fmt, ...) {
}

void osSyncPrintf(const char* fmt, ...) {
}

void rmonPrintf(const char* fmt, ...) {
}
