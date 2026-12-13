#include "global.h"

#undef osSyncPrintf

void osSyncPrintfUnused(const char* fmt, ...) {
}

void osSyncPrintf(const char* fmt, ...) {
}

void rmonPrintf(const char* fmt, ...) {
}
