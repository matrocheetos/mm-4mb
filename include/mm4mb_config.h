#ifndef MM4MB_CONFIG_H
#define MM4MB_CONFIG_H

#ifndef MM_4MB_MODE
#define MM_4MB_MODE 1
#endif

#if MM_4MB_MODE
#define MM_4MB_DISABLE_HIRES 1
#define MM_4MB_DISABLE_MOTION_BLUR 1
#ifndef MM_4MB_MOTION_BLUR_MODE
/* 0 = OFF, 1 = DOUBLE_BUFFER (0 B extra), 2 = HYBRID_DEMAND (ZeldaArena on-demand + DOUBLE_BUFFER fallback) */
#define MM_4MB_MOTION_BLUR_MODE 2
#endif
#define MM_4MB_SMALL_AUDIO_HEAP 1
#define MM_4MB_DYNAMIC_SKYBOX 1
#define MM_4MB_COMPACT_SKYBOX 1
#define MM_4MB_OOT_PAUSE_BG 1
#define MM_4MB_OOT_LENS 1
#define MM_4MB_DEMAND_PICTO 1
#define MM_4MB_VISFBUF_ZBUF 1
#ifndef MM_4MB_MEM_HUD
#define MM_4MB_MEM_HUD 1
#endif
#ifndef MM_4MB_MEM_HUD_DEFAULT_ON
#define MM_4MB_MEM_HUD_DEFAULT_ON 0
#endif
#define MM_4MB_DEMAND_OBJECTS 1
#define MM_4MB_SINGLE_ROOM_LOAD 1
#define MM_4MB_CPU_OPTS 1
#define MM_4MB_USB_LOG 0
#else
#define MM_4MB_DISABLE_HIRES 0
#define MM_4MB_DISABLE_MOTION_BLUR 0
#ifndef MM_4MB_MOTION_BLUR_MODE
#define MM_4MB_MOTION_BLUR_MODE 0
#endif
#define MM_4MB_SMALL_AUDIO_HEAP 0
#define MM_4MB_DYNAMIC_SKYBOX 0
#define MM_4MB_COMPACT_SKYBOX 0
#define MM_4MB_OOT_PAUSE_BG 0
#define MM_4MB_OOT_LENS 0
#define MM_4MB_DEMAND_PICTO 0
#define MM_4MB_VISFBUF_ZBUF 0
#define MM_4MB_MEM_HUD 0
#define MM_4MB_MEM_HUD_DEFAULT_ON 0
#define MM_4MB_DEMAND_OBJECTS 0
#define MM_4MB_SINGLE_ROOM_LOAD 0
#define MM_4MB_CPU_OPTS 0
#define MM_4MB_USB_LOG 0
#endif

#ifndef MM_4MB_DEBUG_LOG
#define MM_4MB_DEBUG_LOG 0
#endif

#ifdef _LANGUAGE_C
#if MM_4MB_DEBUG_LOG
void MM4MB_DebugLog(const char* fmt, ...);
#define MM4MB_DBG_LOG(...) MM4MB_DebugLog(__VA_ARGS__)
#else
#define MM4MB_DBG_LOG(...) ((void)0)
#endif
#endif

#endif
