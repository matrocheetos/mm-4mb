#ifndef PR_OS_LIBC_H
#define PR_OS_LIBC_H

#include "stdarg.h"

#ifdef _LANGUAGE_C
#include "mm4mb_config.h"

#ifdef __GNUC__
void bzero(void* begin, unsigned int length);
int bcmp(const void* __s1, const void* __s2, unsigned int __n);
void bcopy(const void* __src, void* __dest, unsigned int __n);
#else
void bzero(void* begin, int length);
int bcmp(const void* __s1, const void* __s2, int __n);
void bcopy(const void* __src, void* __dest, int __n);
#endif

#if MM_4MB_MODE && !DEBUG_FEATURES && !MM_4MB_USB_LOG
#define osSyncPrintf(...) ((void)0)
#else
void osSyncPrintf(const char* fmt, ...);
#endif
#endif

#endif
