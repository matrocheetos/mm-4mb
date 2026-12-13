#include "mm4mb_config.h"

ENTRY(entrypoint);

ASSERT ((_bootSegmentRomEnd <= 0x101000), "Error: _bootSegmentRomEnd is larger than 1 MB");

#if MM_4MB_DISABLE_HIRES
ASSERT ((_framebuffer_loSegmentEnd <= 0x8007F000), "Error: framebuffer_lo overflows into makerom.");
ASSERT ((_buffersSegmentEnd < 0x803FFFC0), "Error: The game is overflowing the 4MB RAM limit for non-overlay segments.");
ASSERT ((_framebuffer_hiSegmentStart == 0x803FFFC0), "Error: framebuffer_hi shifted?");
#else
// TODO: This should be checking for an address a lot earlier than this one.
ASSERT ((_buffersSegmentEnd < 0x80780000), "Error: The game is overflowing the RAM limit for non-overlay segments.");
ASSERT ((_framebuffer_hiSegmentStart == 0x80780000), "Error: framebuffer_hi shifted?");
#endif
