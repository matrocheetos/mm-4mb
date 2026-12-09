#include "mm4mb_config.h"
#include "z64message.h"
#include "message_data_static.h"

#if MM_4MB_MODE

#undef DEFINE_MESSAGE
#define DEFINE_MESSAGE(textId, type, yPos, msg) { textId, (((type) & 0xF) << 4) | ((yPos) & 0xF), _message_##textId },

MessageTableEntry gMM4MBMessageTableNES[] = {
#include "assets/text/message_data.h"
    { 0xFFFF, 0, NULL },
};

#undef DEFINE_MESSAGE

#endif
