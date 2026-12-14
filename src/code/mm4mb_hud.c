#include "mm4mb_hud.h"

#if MM_4MB_MEM_HUD

#include "global.h"
#include "gfxalloc.h"
#include "libc64/malloc.h"
#include "z64speed_meter.h"
#include "zelda_arena.h"

static bool sHudEnabled = (MM_4MB_MEM_HUD_DEFAULT_ON != 0);
static PlayState* sLastPlay = NULL;
static s16 sLastSceneId = -1;
static size_t sMinZeldaFree = 0;

void MM4MB_DrawMemHud(PlayState* play) {
    Input* input;
    GraphicsContext* gfxCtx;
    Gfx* gfx;
    Gfx* gfxHead;
    GfxPrint printer;
    size_t sysMaxFree = 0;
    size_t sysFree = 0;
    size_t sysAlloc = 0;
    size_t zeldaMaxFree = 0;
    size_t zeldaFree = 0;
    size_t zeldaAlloc = 0;
    ptrdiff_t thaRemSigned;
    u32 thaRem;
    u32 objUsed = 0;
    u32 objTotal = 0;
    u32 sceneSize = 0;
    u32 roomBufSize = 0;
    u32 frameTenths;
    u32 rspTenths;
    u32 rdpTenths;
    s32 objCount;
    s32 i;

    if (play == NULL) {
        return;
    }

    if (ZeldaArena_IsInitialized()) {
        ZeldaArena_GetSizes(&zeldaMaxFree, &zeldaFree, &zeldaAlloc);
    }

    if ((sLastPlay != play) || (sLastSceneId != play->sceneId)) {
        sLastPlay = play;
        sLastSceneId = play->sceneId;
        sMinZeldaFree = zeldaFree;
    } else if (zeldaFree < sMinZeldaFree) {
        sMinZeldaFree = zeldaFree;
    }

    input = CONTROLLER1(&play->state);
    if (CHECK_BTN_ALL(input->cur.button, BTN_L | BTN_R) && CHECK_BTN_ALL(input->press.button, BTN_DUP)) {
        sHudEnabled = !sHudEnabled;
    }

    if (!sHudEnabled) {
        return;
    }

    gfxCtx = play->state.gfxCtx;
    if ((gfxCtx == NULL) || (THGA_GetRemaining(&gfxCtx->polyOpa) < 0x1800)) {
        return;
    }

    if (MallocIsInitialized()) {
        GetFreeArena(&sysMaxFree, &sysFree, &sysAlloc);
    }

    thaRemSigned = THA_GetRemaining(&play->state.tha);
    thaRem = (thaRemSigned > 0) ? (u32)thaRemSigned : 0;

    objCount = play->objectCtx.numEntries;
    if (objCount > ARRAY_COUNT(play->objectCtx.slots)) {
        objCount = ARRAY_COUNT(play->objectCtx.slots);
    }

    for (i = 0; i < objCount; i++) {
        s16 rawId = play->objectCtx.slots[i].id;
        s32 objId = ABS_ALT(rawId);

        if ((play->objectCtx.slots[i].segment != NULL) && (objId > OBJECT_INVALID) && (objId < OBJECT_ID_MAX)) {
            if (gObjectTable[objId].vromEnd > gObjectTable[objId].vromStart) {
                objUsed += (u32)(gObjectTable[objId].vromEnd - gObjectTable[objId].vromStart);
            }
        }
    }

    if ((play->objectCtx.spaceStart != NULL) && (play->objectCtx.spaceEnd != NULL) &&
        ((uintptr_t)play->objectCtx.spaceEnd >= (uintptr_t)play->objectCtx.spaceStart)) {
        objTotal = (u32)((uintptr_t)play->objectCtx.spaceEnd - (uintptr_t)play->objectCtx.spaceStart);
    }

    if (play->loadedScene != NULL) {
        if (play->loadedScene->segment.vromEnd > play->loadedScene->segment.vromStart) {
            sceneSize = (u32)(play->loadedScene->segment.vromEnd - play->loadedScene->segment.vromStart);
        }
    } else if ((play->sceneId >= 0) && (play->sceneId < SCENE_MAX)) {
        if (gSceneTable[play->sceneId].segment.vromEnd > gSceneTable[play->sceneId].segment.vromStart) {
            sceneSize =
                (u32)(gSceneTable[play->sceneId].segment.vromEnd - gSceneTable[play->sceneId].segment.vromStart);
        }
    }

    if ((play->roomCtx.bufPtrs[0] != NULL) && (play->roomCtx.bufPtrs[1] != NULL) &&
        ((uintptr_t)play->roomCtx.bufPtrs[1] >= (uintptr_t)play->roomCtx.bufPtrs[0])) {
        roomBufSize = (u32)((uintptr_t)play->roomCtx.bufPtrs[1] - (uintptr_t)play->roomCtx.bufPtrs[0]);
    }

    frameTenths = (u32)(OS_CYCLES_TO_USEC(gGraphUpdatePeriod) / 100);
    rspTenths = (u32)(OS_CYCLES_TO_USEC(gRSPGfxTimeTotal) / 100);
    rdpTenths = (u32)(OS_CYCLES_TO_USEC(gRDPTimeTotal) / 100);

    GfxPrint_Init(&printer);

    OPEN_DISPS(gfxCtx);

    gfxHead = POLY_OPA_DISP;
    gfx = Gfx_Open(gfxHead);
    gSPDisplayList(DEBUG_DISP++, gfx);

    GfxPrint_Open(&printer, gfx);
    GfxPrint_SetColor(&printer, 255, 255, 255, 255);

    GfxPrint_SetPos(&printer, 1, 1);
    GfxPrint_Printf(&printer, "4MB:%uK Sys:%uK THA:%uK", (u32)(osMemSize >> 10), (u32)(sysFree >> 10), thaRem >> 10);

    GfxPrint_SetPos(&printer, 1, 2);
    GfxPrint_Printf(&printer, "Obj:%u/%uK Scn:%uK Rm:%uK", objUsed >> 10, objTotal >> 10, sceneSize >> 10,
                    roomBufSize >> 10);

    GfxPrint_SetPos(&printer, 1, 3);
    GfxPrint_Printf(&printer, "ZA:%uK Max:%uK Min:%uK", (u32)(zeldaFree >> 10), (u32)(zeldaMaxFree >> 10),
                    (u32)(sMinZeldaFree >> 10));

    GfxPrint_SetPos(&printer, 1, 4);
    GfxPrint_Printf(&printer, "F:%u.%ums RSP:%u.%u RDP:%u.%u", frameTenths / 10, frameTenths % 10, rspTenths / 10,
                    rspTenths % 10, rdpTenths / 10, rdpTenths % 10);

    gfx = GfxPrint_Close(&printer);
    gSPEndDisplayList(gfx++);
    Gfx_Close(gfxHead, gfx);
    POLY_OPA_DISP = gfx;

    CLOSE_DISPS(gfxCtx);

    GfxPrint_Destroy(&printer);
}

#else

void MM4MB_DrawMemHud(struct PlayState* play) {
    (void)play;
}

#endif
