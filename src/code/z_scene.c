#include "global.h"
#include "mm4mb_config.h"
#if MM_4MB_DEMAND_OBJECTS
#include "zelda_arena.h"
#endif

static RomFile sSceneTextureFiles[9] = {
    ROM_FILE_UNSET, // Default
    ROM_FILE(scene_texture_01),
    ROM_FILE(scene_texture_02),
    ROM_FILE(scene_texture_03),
    ROM_FILE(scene_texture_04),
    ROM_FILE(scene_texture_05),
    ROM_FILE(scene_texture_06),
    ROM_FILE(scene_texture_07),
    ROM_FILE(scene_texture_08),
};

/**
 * Spawn an object file of a specified ID that will persist through room changes.
 *
 * This waits for the file to be fully loaded, the data is available when the function returns.
 *
 * @return The new object slot corresponding to the requested object ID.
 *
 * @note This function is not meant to be called externally to spawn object files on the fly.
 * When an object is spawned with this function, all objects that come before it in the entry list will be treated as
 * persistent, which will likely cause either the amount of free slots or object space memory to run out.
 * This function is only meant to be called internally on scene load, before the object list from any room is processed.
 */
s32 Object_SpawnPersistent(ObjectContext* objectCtx, s16 id) {
    size_t size;

    objectCtx->slots[objectCtx->numEntries].id = id;
    size = gObjectTable[id].vromEnd - gObjectTable[id].vromStart;

    //! FAKE:
    if (1) {}

    if (size != 0) {
        DmaMgr_RequestSync(objectCtx->slots[objectCtx->numEntries].segment, gObjectTable[id].vromStart, size);
    }

    objectCtx->slots[objectCtx->numEntries].loadFlags = MM_OBJ_FLAG_NONE;
    objectCtx->slots[objectCtx->numEntries].unused3 = 0;

    if (objectCtx->numEntries < ARRAY_COUNT(objectCtx->slots) - 1) {
        objectCtx->slots[objectCtx->numEntries + 1].segment =
            (void*)ALIGN16((uintptr_t)objectCtx->slots[objectCtx->numEntries].segment + size);
    }

    objectCtx->numEntries++;
    objectCtx->numPersistentEntries = objectCtx->numEntries;

    return objectCtx->numEntries - 1;
}

#if MM_4MB_MODE
#if !MM_4MB_DEMAND_OBJECTS
#include "src/code/mm4mb_scene_obj_table.inc.c"
#endif

static s16 Object_GetSceneSubKeepId(PlayState* play) {
    SceneCmd* cmd = play->sceneSegment;
    bool followedAlt = false;

    if (cmd == NULL) {
        return OBJECT_INVALID;
    }

    while (true) {
        u32 cmdId = cmd->base.code;

        if ((cmdId == SCENE_CMD_ID_END) || (cmdId >= SCENE_CMD_MAX)) {
            break;
        }

        if ((cmdId == SCENE_CMD_ID_ALTERNATE_HEADER_LIST) && !followedAlt && (gSaveContext.sceneLayer != 0)) {
            SceneCmd* altHeader =
                ((SceneCmd**)Lib_SegmentedToVirtual(cmd->altHeaders.segment))[gSaveContext.sceneLayer - 1];

            if (altHeader != NULL) {
                cmd = Lib_SegmentedToVirtual(altHeader);
                followedAlt = true;
                continue;
            }
        } else if (cmdId == SCENE_CMD_ID_SPECIAL_FILES) {
            return cmd->specialFiles.subKeepId;
        }

        cmd++;
    }

    return OBJECT_INVALID;
}

#if MM_4MB_DEMAND_OBJECTS
#define MM_4MB_PAUSE_SCRATCH_MIN (752 * 1024)

static PlayState* sObjPlayState = NULL;
static uintptr_t sObjPersistentEnd = 0;

static size_t Object_EstimatePersistentSpace(PlayState* play) {
    size_t total = 0;
    size_t linkChildSize = ALIGN16(gObjectTable[OBJECT_LINK_CHILD].vromEnd - gObjectTable[OBJECT_LINK_CHILD].vromStart);
    size_t stkSize = ALIGN16(gObjectTable[OBJECT_STK].vromEnd - gObjectTable[OBJECT_STK].vromStart);
    s16 subKeepId = Object_GetSceneSubKeepId(play);

    total += ALIGN16(gObjectTable[GAMEPLAY_KEEP].vromEnd - gObjectTable[GAMEPLAY_KEEP].vromStart);
    total += MAX(linkChildSize, stkSize);

    if ((subKeepId > OBJECT_INVALID) && (subKeepId < OBJECT_ID_MAX)) {
        total += ALIGN16(gObjectTable[subKeepId].vromEnd - gObjectTable[subKeepId].vromStart);
    }

    return ALIGN16(total + 256);
}
#else
static size_t Object_EstimateExactObjectSpace(PlayState* play) {
    size_t total = 0;
    s16 subKeepId = Object_GetSceneSubKeepId(play);
    u8 form = GET_PLAYER_FORM;
    u32 i;

    total += ALIGN16(gObjectTable[GAMEPLAY_KEEP].vromEnd - gObjectTable[GAMEPLAY_KEEP].vromStart);
    total += ALIGN16(gObjectTable[OBJECT_LINK_CHILD].vromEnd - gObjectTable[OBJECT_LINK_CHILD].vromStart);
    if (form != PLAYER_FORM_HUMAN) {
        s16 formObjId = gPlayerFormObjectIds[form];

        if ((formObjId > OBJECT_INVALID) && (formObjId < OBJECT_ID_MAX)) {
            total += ALIGN16(gObjectTable[formObjId].vromEnd - gObjectTable[formObjId].vromStart);
        }
    }

    if ((subKeepId > OBJECT_INVALID) && (subKeepId < OBJECT_ID_MAX)) {
        total += ALIGN16(gObjectTable[subKeepId].vromEnd - gObjectTable[subKeepId].vromStart);
    }

    if ((play->sceneId >= 0) && (play->sceneId < (s32)ARRAY_COUNT(sMm4mbSceneLayer0Objs))) {
        const Mm4mbSceneObjSpan* span =
            (gSaveContext.sceneLayer != 0) ? &sMm4mbSceneAltObjs[play->sceneId] : &sMm4mbSceneLayer0Objs[play->sceneId];

        for (i = 0; i < span->count; i++) {
            u16 objId = sMm4mbSceneObjIds[span->offset + i];

            if (objId < OBJECT_ID_MAX) {
                total += ALIGN16(gObjectTable[objId].vromEnd - gObjectTable[objId].vromStart);
            }
        }
    }

    return ALIGN16(total + (4 * 1024));
}

static size_t Object_EstimatePostInitReserve(PlayState* play) {
    SceneCmd* cmd = play->sceneSegment;
    bool followedAlt = false;
    u8 roomListCount = 0;
    RomFile* roomListFiles = NULL;
    u8 transCount = 0;
    TransitionActorEntry* transList = NULL;
    s16 skyboxId = SKYBOX_NONE;
    s32 areaTexIdx = 0;
    size_t roomReserve = 0;
    size_t skyboxReserve = 0;
    size_t areaTexReserve = 0;
    u32 i;

    if (cmd == NULL) {
        return 220 * 1024;
    }

    while (true) {
        u32 cmdId = cmd->base.code;

        if ((cmdId == SCENE_CMD_ID_END) || (cmdId >= SCENE_CMD_MAX)) {
            break;
        }

        switch (cmdId) {
            case SCENE_CMD_ID_ALTERNATE_HEADER_LIST:
                if (!followedAlt && (gSaveContext.sceneLayer != 0)) {
                    SceneCmd* altHeader =
                        ((SceneCmd**)Lib_SegmentedToVirtual(cmd->altHeaders.segment))[gSaveContext.sceneLayer - 1];

                    if (altHeader != NULL) {
                        cmd = Lib_SegmentedToVirtual(altHeader);
                        followedAlt = true;
                        continue;
                    }
                }
                break;

            case SCENE_CMD_ID_ROOM_LIST:
                roomListCount = cmd->roomList.num;
                roomListFiles = Lib_SegmentedToVirtual(cmd->roomList.segment);
                break;

            case SCENE_CMD_ID_TRANSI_ACTOR_LIST:
                transCount = cmd->transitionActorList.num;
                transList = Lib_SegmentedToVirtual(cmd->transitionActorList.segment);
                break;

            case SCENE_CMD_ID_SKYBOX_SETTINGS:
                skyboxId = cmd->skyboxSettings.skyboxId & 3;
                areaTexIdx = cmd->skyboxSettings.data1;
                break;

            default:
                break;
        }

        cmd++;
    }

    if ((roomListFiles != NULL) && (roomListCount > 0)) {
        for (i = 0; i < roomListCount; i++) {
            size_t sz = roomListFiles[i].vromEnd - roomListFiles[i].vromStart;

            roomReserve = MAX(sz, roomReserve);
        }

        if ((transList != NULL) && (transCount > 0)) {
            for (i = 0; i < transCount; i++) {
                s32 frontRoom = transList[i].sides[0].room;
                s32 backRoom = transList[i].sides[1].room;
                size_t frontSize =
                    (frontRoom < 0) ? 0 : roomListFiles[frontRoom].vromEnd - roomListFiles[frontRoom].vromStart;
                size_t backSize =
                    (backRoom < 0) ? 0 : roomListFiles[backRoom].vromEnd - roomListFiles[backRoom].vromStart;
                size_t cumul = (frontRoom != backRoom) ? (frontSize + backSize) : frontSize;

                roomReserve = MAX(cumul, roomReserve);
            }
        }
    }

    if (skyboxId == SKYBOX_NORMAL_SKY) {
        skyboxReserve = (49 * 1024) + (17 * 1024);
    } else if (skyboxId != SKYBOX_NONE) {
        skyboxReserve = 17 * 1024;
    }

    if ((areaTexIdx > 0) && (areaTexIdx < (s32)ARRAY_COUNT(sSceneTextureFiles))) {
        areaTexReserve = sSceneTextureFiles[areaTexIdx].vromEnd - sSceneTextureFiles[areaTexIdx].vromStart;
    }

    return ALIGN16((260 * 1024) + roomReserve + skyboxReserve + areaTexReserve);
}
#endif
#endif

void Object_InitContext(GameState* gameState, ObjectContext* objectCtx) {
    PlayState* play = (PlayState*)gameState;
    s32 pad;
    u32 spaceSize;
    s32 i;

    if (play->sceneId == SCENE_CLOCKTOWER || play->sceneId == SCENE_TOWN || play->sceneId == SCENE_BACKTOWN ||
        play->sceneId == SCENE_ICHIBA) {
        spaceSize = 1530 * 1024;
    } else if (play->sceneId == SCENE_MILK_BAR) {
        spaceSize = 1580 * 1024;
    } else if (play->sceneId == SCENE_00KEIKOKU) {
        spaceSize = 1470 * 1024;
    } else {
        spaceSize = 1380 * 1024;
    }

#if MM_4MB_DEMAND_OBJECTS
    {
        size_t persistentSpace = Object_EstimatePersistentSpace(play);

        spaceSize = MAX(persistentSpace, MM_4MB_PAUSE_SCRATCH_MIN);
        sObjPlayState = play;
        sObjPersistentEnd = 0;
    }
#elif MM_4MB_MODE
    {
        size_t thaRem = THA_GetRemaining(&gameState->tha);
        const size_t minReserve = Object_EstimatePostInitReserve(play);
        const size_t exactObjSpace = Object_EstimateExactObjectSpace(play);

        if ((exactObjSpace > 0) && (spaceSize > exactObjSpace)) {
            spaceSize = exactObjSpace;
        }

        if ((thaRem > minReserve) && (spaceSize > (thaRem - minReserve))) {
            spaceSize = ALIGN16(thaRem - minReserve);
        }
    }
#endif

    objectCtx->numEntries = 0;
    objectCtx->numPersistentEntries = 0;
    objectCtx->mainKeepSlot = 0;
    objectCtx->subKeepSlot = 0;

    for (i = 0; i < ARRAY_COUNT(objectCtx->slots); i++) {
        objectCtx->slots[i].id = OBJECT_INVALID;
        objectCtx->slots[i].loadFlags = MM_OBJ_FLAG_NONE;
        objectCtx->slots[i].unused3 = 0;
        objectCtx->slots[i].segment = NULL;
    }

    objectCtx->spaceStart = objectCtx->slots[0].segment = THA_AllocTailAlign16(&gameState->tha, spaceSize);
    objectCtx->spaceEnd = (void*)((u32)objectCtx->spaceStart + spaceSize);
    objectCtx->mainKeepSlot = Object_SpawnPersistent(objectCtx, GAMEPLAY_KEEP);

    gSegments[0x04] = OS_K0_TO_PHYSICAL(objectCtx->slots[objectCtx->mainKeepSlot].segment);
}

void Object_UpdateEntries(ObjectContext* objectCtx) {
    s32 i;
    ObjectEntry* entry = &objectCtx->slots[0];
    RomFile* objectFile;
    size_t size;

    for (i = 0; i < objectCtx->numEntries; i++) {
        if ((entry->id < 0) && !(entry->loadFlags & MM_OBJ_FLAG_DEFERRED)) {
            s32 id = -entry->id;

            if (entry->dmaReq.vromAddr == 0) {
                objectFile = &gObjectTable[id];
                size = objectFile->vromEnd - objectFile->vromStart;

                if (size == 0) {
                    entry->id = OBJECT_INVALID;
                } else {
                    osCreateMesgQueue(&entry->loadQueue, &entry->loadMsg, 1);
                    DmaMgr_RequestAsync(&entry->dmaReq, entry->segment, objectFile->vromStart, size, 0,
                                        &entry->loadQueue, NULL);
                }
            } else if (osRecvMesg(&entry->loadQueue, NULL, OS_MESG_NOBLOCK) == 0) {
                entry->id = id;
            }
        }

        entry++;
    }
}

#if MM_4MB_DEMAND_OBJECTS
static bool Object_IsSlotUsedByActors(PlayState* play, s32 slot) {
    s32 category;

    if (play == NULL) {
        return true;
    }

    for (category = 0; category < ACTORCAT_MAX; category++) {
        Actor* actor = play->actorCtx.actorLists[category].first;

        while (actor != NULL) {
            if (actor->objectSlot == slot) {
                return true;
            }
            actor = actor->next;
        }
    }

    return false;
}

static void Object_ReleaseSlot(ObjectContext* objectCtx, s32 slot) {
    ObjectEntry* entry = &objectCtx->slots[slot];

    if ((entry->segment != NULL) && (entry->loadFlags & MM_OBJ_FLAG_ZELDARENA)) {
        ZeldaArena_Free(entry->segment);
    }

    entry->segment = NULL;
    entry->dmaReq.vromAddr = 0;

    if (entry->unused3 & MM_OBJ_ROOM_IN_CUR) {
        if (entry->id > 0) {
            entry->id = -entry->id;
        }
        entry->loadFlags = MM_OBJ_FLAG_DEFERRED;
    } else {
        entry->id = OBJECT_INVALID;
        entry->loadFlags = MM_OBJ_FLAG_NONE;
        entry->unused3 = 0;
    }
}

static void Object_TrimTrailingInvalidSlots(ObjectContext* objectCtx) {
    while (objectCtx->numEntries > objectCtx->numPersistentEntries) {
        if (objectCtx->slots[objectCtx->numEntries - 1].id == OBJECT_INVALID) {
            objectCtx->numEntries--;
        } else {
            break;
        }
    }
}

void Object_PruneRoomObjects(PlayState* play) {
    ObjectContext* objectCtx;
    s32 i;

    if (play == NULL) {
        return;
    }

    objectCtx = &play->objectCtx;
    for (i = objectCtx->numPersistentEntries; i < objectCtx->numEntries; i++) {
        ObjectEntry* entry = &objectCtx->slots[i];

        if ((entry->id != OBJECT_INVALID) && !(entry->unused3 & MM_OBJ_ROOM_IN_CUR)) {
            if (!Object_IsSlotUsedByActors(play, i)) {
                Object_ReleaseSlot(objectCtx, i);
            }
        }
    }
    Object_TrimTrailingInvalidSlots(objectCtx);
}

void Object_PruneUnused(PlayState* play, bool allowDirectRef) {
    ObjectContext* objectCtx;
    s32 pass;
    s32 i;

    if (play == NULL) {
        return;
    }

    objectCtx = &play->objectCtx;
    // Pass 0 prioritizes old-room slots no longer in curRoom; pass 1 evicts unreferenced curRoom slots.
    for (pass = 0; pass < 2; pass++) {
        for (i = objectCtx->numPersistentEntries; i < objectCtx->numEntries; i++) {
            ObjectEntry* entry = &objectCtx->slots[i];
            bool isCur = (entry->unused3 & MM_OBJ_ROOM_IN_CUR) != 0;

            if ((entry->id <= 0) || (entry->segment == NULL)) {
                continue;
            }
            if ((pass == 0) && isCur) {
                continue;
            }
            if (isCur && ((ABS_ALT(entry->id) == OBJECT_FALL) || (ABS_ALT(entry->id) == OBJECT_MOONSTON))) {
                continue;
            }
            if (!allowDirectRef && isCur && (entry->loadFlags & MM_OBJ_FLAG_DIRECT_REF)) {
                continue;
            }
            if (!Object_IsSlotUsedByActors(play, i)) {
                Object_ReleaseSlot(objectCtx, i);
            }
        }
    }
    Object_TrimTrailingInvalidSlots(objectCtx);
}

void Object_ReleaseSlotIfUnused(PlayState* play, s32 slot) {
    ObjectContext* objectCtx;
    ObjectEntry* entry;

    if (play == NULL) {
        return;
    }

    objectCtx = &play->objectCtx;
    if ((slot < objectCtx->numPersistentEntries) || (slot >= objectCtx->numEntries)) {
        return;
    }

    entry = &objectCtx->slots[slot];
    if ((entry->id <= 0) || (entry->segment == NULL)) {
        return;
    }

    if (!Object_IsSlotUsedByActors(play, slot)) {
        Object_ReleaseSlot(objectCtx, slot);
        Object_TrimTrailingInvalidSlots(objectCtx);
    }
}

static void* Object_FindSpaceFit(ObjectContext* objectCtx, size_t alignedSize) {
    uintptr_t spaceFloor = ALIGN16(sObjPersistentEnd);
    uintptr_t spaceEnd = (uintptr_t)objectCtx->spaceEnd & ~(uintptr_t)0xF;
    s32 pass;

    if ((sObjPersistentEnd == 0) || (spaceFloor >= spaceEnd) || (alignedSize > (spaceEnd - spaceFloor))) {
        return NULL;
    }

    // Bidirectional placement to prevent fragmentation in Termina Field and large scenes:
    // - Large objects (>= 16 KiB) grow upward from sObjPersistentEnd
    // - Small objects (< 16 KiB) grow downward from spaceEnd
    if (alignedSize < (16 * 1024)) {
        uintptr_t candidate = spaceEnd - alignedSize;

        for (pass = 0; pass < objectCtx->numEntries; pass++) {
            bool bumped = false;
            s32 i;

            for (i = objectCtx->numPersistentEntries; i < objectCtx->numEntries; i++) {
                ObjectEntry* other = &objectCtx->slots[i];

                if ((other->loadFlags & MM_OBJ_FLAG_IN_SPACE) && (other->segment != NULL)) {
                    s16 otherId = ABS_ALT(other->id);
                    size_t otherSize;
                    uintptr_t segStart = (uintptr_t)other->segment;
                    uintptr_t segEnd;

                    if ((otherId <= OBJECT_INVALID) || (otherId >= OBJECT_ID_MAX)) {
                        continue;
                    }
                    otherSize = ALIGN16(gObjectTable[otherId].vromEnd - gObjectTable[otherId].vromStart);
                    segEnd = segStart + otherSize;
                    if ((candidate < segEnd) && ((candidate + alignedSize) > segStart)) {
                        if (segStart < (spaceFloor + alignedSize)) {
                            return NULL;
                        }
                        candidate = (segStart - alignedSize) & ~(uintptr_t)0xF;
                        bumped = true;
                    }
                }
            }

            if (!bumped) {
                break;
            }
        }

        if (candidate >= spaceFloor) {
            return (void*)candidate;
        }
        return NULL;
    }

    {
        uintptr_t candidate = spaceFloor;

        for (pass = 0; pass < objectCtx->numEntries; pass++) {
            bool bumped = false;
            s32 i;

            for (i = objectCtx->numPersistentEntries; i < objectCtx->numEntries; i++) {
                ObjectEntry* other = &objectCtx->slots[i];

                if ((other->loadFlags & MM_OBJ_FLAG_IN_SPACE) && (other->segment != NULL)) {
                    s16 otherId = ABS_ALT(other->id);
                    size_t otherSize;
                    uintptr_t segStart = (uintptr_t)other->segment;
                    uintptr_t segEnd;

                    if ((otherId <= OBJECT_INVALID) || (otherId >= OBJECT_ID_MAX)) {
                        continue;
                    }
                    otherSize = ALIGN16(gObjectTable[otherId].vromEnd - gObjectTable[otherId].vromStart);
                    segEnd = segStart + otherSize;
                    if ((candidate < segEnd) && ((candidate + alignedSize) > segStart)) {
                        candidate = ALIGN16(segEnd);
                        bumped = true;
                    }
                }
            }

            if (!bumped) {
                break;
            }
        }

        if ((candidate + alignedSize) <= spaceEnd) {
            return (void*)candidate;
        }
    }

    return NULL;
}

static s32 Object_LoadDeferredSlot(ObjectContext* objectCtx, s32 slot) {
    ObjectEntry* entry = &objectCtx->slots[slot];
    s16 objId = ABS_ALT(entry->id);
    size_t vromSize;
    size_t alignedSize;
    void* seg = NULL;
    PlayState* play = (sObjPlayState != NULL && &sObjPlayState->objectCtx == objectCtx) ? sObjPlayState : NULL;

    if ((objId <= OBJECT_INVALID) || (objId >= OBJECT_ID_MAX)) {
        entry->id = OBJECT_INVALID;
        entry->loadFlags = MM_OBJ_FLAG_NONE;
        return OBJECT_SLOT_NONE;
    }

    vromSize = gObjectTable[objId].vromEnd - gObjectTable[objId].vromStart;
    if (vromSize == 0) {
        entry->segment = NULL;
        entry->loadFlags = MM_OBJ_FLAG_NONE;
        entry->id = objId;
        return slot;
    }

    alignedSize = ALIGN16(vromSize);

    seg = Object_FindSpaceFit(objectCtx, alignedSize);
    if (seg != NULL) {
        entry->loadFlags = (entry->loadFlags & ~(MM_OBJ_FLAG_DEFERRED | MM_OBJ_FLAG_ZELDARENA)) | MM_OBJ_FLAG_IN_SPACE;
    } else if (ZeldaArena_IsInitialized()) {
        seg = ZeldaArena_MallocR(alignedSize);
        if (seg == NULL) {
            Object_PruneUnused(play, false);
            seg = Object_FindSpaceFit(objectCtx, alignedSize);
            if (seg != NULL) {
                entry->loadFlags =
                    (entry->loadFlags & ~(MM_OBJ_FLAG_DEFERRED | MM_OBJ_FLAG_ZELDARENA)) | MM_OBJ_FLAG_IN_SPACE;
            } else {
                seg = ZeldaArena_MallocR(alignedSize);
            }
        }
        if ((seg == NULL) && !(entry->loadFlags & MM_OBJ_FLAG_IN_SPACE)) {
            Object_PruneUnused(play, true);
            seg = Object_FindSpaceFit(objectCtx, alignedSize);
            if (seg != NULL) {
                entry->loadFlags =
                    (entry->loadFlags & ~(MM_OBJ_FLAG_DEFERRED | MM_OBJ_FLAG_ZELDARENA)) | MM_OBJ_FLAG_IN_SPACE;
            } else {
                seg = ZeldaArena_MallocR(alignedSize);
            }
        }
        if ((seg != NULL) && !(entry->loadFlags & MM_OBJ_FLAG_IN_SPACE)) {
            entry->loadFlags =
                (entry->loadFlags & ~(MM_OBJ_FLAG_DEFERRED | MM_OBJ_FLAG_IN_SPACE)) | MM_OBJ_FLAG_ZELDARENA;
        }
    }

    if (seg == NULL) {
        MM4MB_DBG_LOG("[MM4MB_DBG] ObjDeferFail objId=%d need=%u\n", objId, (u32)alignedSize);
        return OBJECT_SLOT_NONE;
    }

    entry->segment = seg;
    entry->dmaReq.vromAddr = 0;
    DmaMgr_RequestSync(entry->segment, gObjectTable[objId].vromStart, vromSize);
    entry->id = objId;

    return slot;
}

static s32 Object_GetSlotImpl(ObjectContext* objectCtx, s16 objectId, bool markDirectRef) {
    s32 i;
#if MM_4MB_CPU_OPTS
    static ObjectContext* sLastObjCtx = NULL;
    static s16 sLastObjId = OBJECT_INVALID;
    static s32 sLastObjSlot = OBJECT_SLOT_NONE;

    if ((objectCtx == sLastObjCtx) && (objectId == sLastObjId) && (sLastObjSlot >= 0) &&
        (sLastObjSlot < objectCtx->numEntries)) {
        ObjectEntry* cached = &objectCtx->slots[sLastObjSlot];

        if ((ABS_ALT(cached->id) == objectId) && !(cached->loadFlags & MM_OBJ_FLAG_DEFERRED)) {
            if (markDirectRef) {
                cached->loadFlags |= MM_OBJ_FLAG_DIRECT_REF;
            }
            return sLastObjSlot;
        }
    }
#endif

    for (i = 0; i < objectCtx->numEntries; i++) {
        ObjectEntry* entry = &objectCtx->slots[i];

        if (ABS_ALT(entry->id) == objectId) {
            if (entry->loadFlags & MM_OBJ_FLAG_DEFERRED) {
                if (!markDirectRef && (i >= objectCtx->numPersistentEntries) &&
                    !(entry->unused3 & MM_OBJ_ROOM_IN_CUR)) {
                    continue;
                }
                if (Object_LoadDeferredSlot(objectCtx, i) <= OBJECT_SLOT_NONE) {
                    return OBJECT_SLOT_NONE;
                }
            }
            if (markDirectRef) {
                entry->loadFlags |= MM_OBJ_FLAG_DIRECT_REF;
            }
#if MM_4MB_CPU_OPTS
            sLastObjCtx = objectCtx;
            sLastObjId = objectId;
            sLastObjSlot = i;
#endif
            return i;
        }
    }

    return OBJECT_SLOT_NONE;
}

s32 Object_AcquireActorSlot(PlayState* play, ObjectContext* objectCtx, s16 objectId) {
    (void)play;
    return Object_GetSlotImpl(objectCtx, objectId, false);
}
#endif

s32 Object_GetSlot(ObjectContext* objectCtx, s16 objectId) {
#if MM_4MB_DEMAND_OBJECTS
    return Object_GetSlotImpl(objectCtx, objectId, true);
#else
    s32 i;

    for (i = 0; i < objectCtx->numEntries; i++) {
        if (ABS_ALT(objectCtx->slots[i].id) == objectId) {
            return i;
        }
    }

    return OBJECT_SLOT_NONE;
#endif
}

s32 Object_IsLoaded(ObjectContext* objectCtx, s32 slot) {
#if MM_4MB_DEMAND_OBJECTS
    if ((slot < 0) || (slot >= objectCtx->numEntries)) {
        return false;
    }
#endif
    if (objectCtx->slots[slot].id > 0) {
        return true;
    } else {
        return false;
    }
}

void Object_LoadAll(ObjectContext* objectCtx) {
    s32 i;
    s32 id;
    uintptr_t vromSize;

    for (i = 0; i < objectCtx->numEntries; i++) {
        id = objectCtx->slots[i].id;
#if MM_4MB_DEMAND_OBJECTS
        if ((id <= 0) || (objectCtx->slots[i].segment == NULL) ||
            (objectCtx->slots[i].loadFlags & MM_OBJ_FLAG_ZELDARENA)) {
            continue;
        }
#endif
        vromSize = gObjectTable[id].vromEnd - gObjectTable[id].vromStart;

        if (vromSize == 0) {
            continue;
        }

        DmaMgr_RequestSync(objectCtx->slots[i].segment, gObjectTable[id].vromStart, vromSize);
    }
}

void* func_8012F73C(ObjectContext* objectCtx, s32 slot, s16 id) {
    ObjectEntry* entry = &objectCtx->slots[slot];
    RomFile* objectFile = &gObjectTable[id];
    size_t size;
    void* nextPtr;

    entry->id = -id;
    entry->dmaReq.vromAddr = 0;
    size = objectFile->vromEnd - objectFile->vromStart;
    nextPtr = (void*)ALIGN16((uintptr_t)entry->segment + size);

    return nextPtr;
}

// SceneTableEntry Header Command 0x00: Spawn List
void Scene_CommandSpawnList(PlayState* play, SceneCmd* cmd) {
    s32 loadedCount;
    s16 playerObjectId;
    void* objectPtr;

    play->linkActorEntry =
        (ActorEntry*)Lib_SegmentedToVirtual(cmd->spawnList.segment) + play->setupEntranceList[play->curSpawn].spawn;
    if ((PLAYER_GET_START_MODE(play->linkActorEntry) == PLAYER_START_MODE_TELESCOPE) ||
        ((gSaveContext.respawnFlag == 2) && (gSaveContext.respawn[RESPAWN_MODE_RETURN].playerParams ==
                                             PLAYER_PARAMS(0xFF, PLAYER_START_MODE_TELESCOPE)))) {
        // Skull Kid Object
        Object_SpawnPersistent(&play->objectCtx, OBJECT_STK);
        return;
    }

    loadedCount = Object_SpawnPersistent(&play->objectCtx, OBJECT_LINK_CHILD);
    objectPtr = play->objectCtx.slots[play->objectCtx.numEntries].segment;
    play->objectCtx.numEntries = loadedCount;
    play->objectCtx.numPersistentEntries = loadedCount;
    playerObjectId = gPlayerFormObjectIds[GET_PLAYER_FORM];
    gActorOverlayTable[ACTOR_PLAYER].profile->objectId = playerObjectId;
    Object_SpawnPersistent(&play->objectCtx, playerObjectId);

    play->objectCtx.slots[play->objectCtx.numEntries].segment = objectPtr;
}

// SceneTableEntry Header Command 0x01: Actor List
void Scene_CommandActorList(PlayState* play, SceneCmd* cmd) {
    play->numSetupActors = cmd->actorList.num;
    play->setupActorList = Lib_SegmentedToVirtual(cmd->actorList.segment);
    play->actorCtx.halfDaysBit = 0;
}

// SceneTableEntry Header Command 0x02: List of camera data for actor cutscenes
void Scene_CommandActorCutsceneCamList(PlayState* play, SceneCmd* cmd) {
    play->actorCsCamList = Lib_SegmentedToVirtual(cmd->actorCsCamList.segment);
}

// SceneTableEntry Header Command 0x03: Collision Header
void Scene_CommandCollisionHeader(PlayState* play, SceneCmd* cmd) {
    CollisionHeader* colHeader = Lib_SegmentedToVirtual(cmd->colHeader.segment);

    colHeader->vtxList = Lib_SegmentedToVirtual(colHeader->vtxList);
    colHeader->polyList = Lib_SegmentedToVirtual(colHeader->polyList);

    if (colHeader->surfaceTypeList != NULL) {
        colHeader->surfaceTypeList = Lib_SegmentedToVirtual(colHeader->surfaceTypeList);
    }

    if (colHeader->bgCamList != NULL) {
        colHeader->bgCamList = Lib_SegmentedToVirtual(colHeader->bgCamList);
    }

    if (colHeader->waterBoxes != NULL) {
        colHeader->waterBoxes = Lib_SegmentedToVirtual(colHeader->waterBoxes);
    }

    BgCheck_Allocate(&play->colCtx, play, colHeader);
}

// SceneTableEntry Header Command 0x04: Room List
void Scene_CommandRoomList(PlayState* play, SceneCmd* cmd) {
    play->roomList.count = cmd->roomList.num;
    play->roomList.romFiles = Lib_SegmentedToVirtual(cmd->roomList.segment);
}

// SceneTableEntry Header Command 0x06: Entrance List
void Scene_CommandEntranceList(PlayState* play, SceneCmd* cmd) {
    play->setupEntranceList = Lib_SegmentedToVirtual(cmd->entranceList.segment);
}

// SceneTableEntry Header Command 0x07: Special Files
void Scene_CommandSpecialFiles(PlayState* play, SceneCmd* cmd) {
    // @note These quest hint files are identical to OoT's.
    // They are not relevant in this game and the system to process these scripts has been removed.
    static RomFile sNaviQuestHintFiles[2] = {
        ROM_FILE(elf_message_field),
        ROM_FILE(elf_message_ydan),
    };

    if (cmd->specialFiles.subKeepId != OBJECT_INVALID) {
        play->objectCtx.subKeepSlot = Object_SpawnPersistent(&play->objectCtx, cmd->specialFiles.subKeepId);
        // TODO: Segment number enum?
        gSegments[0x05] = OS_K0_TO_PHYSICAL(play->objectCtx.slots[play->objectCtx.subKeepSlot].segment);
    }

#if !MM_4MB_MODE
    if (cmd->specialFiles.naviQuestHintFileId != NAVI_QUEST_HINTS_NONE) {
        play->naviQuestHints = Play_LoadFile(play, &sNaviQuestHintFiles[cmd->specialFiles.naviQuestHintFileId - 1]);
    }
#endif
}

// SceneTableEntry Header Command 0x08: Room Behavior
void Scene_CommandRoomBehavior(PlayState* play, SceneCmd* cmd) {
    play->roomCtx.curRoom.type = cmd->roomBehavior.gpFlag1;
    play->roomCtx.curRoom.environmentType = cmd->roomBehavior.gpFlag2 & 0xFF;
    play->roomCtx.curRoom.lensMode = (cmd->roomBehavior.gpFlag2 >> 8) & 1;
    play->msgCtx.unk12044 = (cmd->roomBehavior.gpFlag2 >> 0xA) & 1;
    play->roomCtx.curRoom.enablePosLights = (cmd->roomBehavior.gpFlag2 >> 0xB) & 1;
    play->envCtx.stormState = (cmd->roomBehavior.gpFlag2 >> 0xC) & 1;
}

// SceneTableEntry Header Command 0x0A: Mesh Header
void Scene_CommandMesh(PlayState* play, SceneCmd* cmd) {
    play->roomCtx.curRoom.roomShape = Lib_SegmentedToVirtual(cmd->mesh.segment);
}

// SceneTableEntry Header Command 0x0B:  Object List
void Scene_CommandObjectList(PlayState* play, SceneCmd* cmd) {
#if MM_4MB_DEMAND_OBJECTS
    s16* objectEntry = Lib_SegmentedToVirtual(cmd->objectList.segment);
    ObjectContext* objectCtx = &play->objectCtx;
    s32 i;
    s32 k;

    if (sObjPersistentEnd == 0) {
        sObjPersistentEnd = (uintptr_t)objectCtx->slots[objectCtx->numPersistentEntries].segment;
    }

    for (i = objectCtx->numPersistentEntries; i < objectCtx->numEntries; i++) {
        objectCtx->slots[i].unused3 &= ~MM_OBJ_ROOM_IN_CUR;
    }

    for (k = 0; k < cmd->objectList.num; k++) {
        s16 objId = objectEntry[k];
        s32 freeSlot = -1;
        bool found = false;

        for (i = 0; i < objectCtx->numEntries; i++) {
            if (ABS_ALT(objectCtx->slots[i].id) == objId) {
                objectCtx->slots[i].unused3 |= MM_OBJ_ROOM_IN_CUR;
                found = true;
                break;
            }
            if ((i >= objectCtx->numPersistentEntries) && (freeSlot < 0) &&
                (objectCtx->slots[i].id == OBJECT_INVALID)) {
                freeSlot = i;
            }
        }

        if (found) {
            continue;
        }

        if ((freeSlot < 0) && (objectCtx->numEntries < ARRAY_COUNT(objectCtx->slots))) {
            freeSlot = objectCtx->numEntries++;
        }

        if (freeSlot >= 0) {
            ObjectEntry* slot = &objectCtx->slots[freeSlot];

            slot->id = -objId;
            slot->segment = NULL;
            slot->loadFlags = MM_OBJ_FLAG_DEFERRED;
            slot->unused3 = MM_OBJ_ROOM_IN_CUR;
            slot->dmaReq.vromAddr = 0;
            if ((objId == OBJECT_FALL) || (objId == OBJECT_MOONSTON)) {
                Object_LoadDeferredSlot(objectCtx, freeSlot);
                slot->loadFlags |= MM_OBJ_FLAG_DIRECT_REF;
            }
        }
    }
#else
    s32 i;
    s32 j;
    s32 k;
    ObjectEntry* firstObject;
    ObjectEntry* entry;
    ObjectEntry* invalidatedEntry;
    s16* objectEntry;
    void* nextPtr;

    objectEntry = Lib_SegmentedToVirtual(cmd->objectList.segment);
    k = 0;
    i = play->objectCtx.numPersistentEntries;
    entry = &play->objectCtx.slots[i];
    firstObject = &play->objectCtx.slots[0];

    while (i < play->objectCtx.numEntries) {
        if (entry->id != *objectEntry) {
            invalidatedEntry = &play->objectCtx.slots[i];

            for (j = i; j < play->objectCtx.numEntries; j++) {
                invalidatedEntry->id = OBJECT_INVALID;
                invalidatedEntry++;
            }

            play->objectCtx.numEntries = i;
            Actor_KillAllWithMissingObject(play, &play->actorCtx);

            continue;
        }

        i++;
        k++;
        objectEntry++;
        entry++;
    }

    while (k < cmd->objectList.num) {
        nextPtr = func_8012F73C(&play->objectCtx, i, *objectEntry);

        if (i < ARRAY_COUNT(play->objectCtx.slots) - 1) {
            firstObject[i + 1].segment = nextPtr;
        }

        i++;
        k++;
        objectEntry++;
    }

    play->objectCtx.numEntries = i;
#endif
}

// SceneTableEntry Header Command 0x0C: Light List
void Scene_CommandLightList(PlayState* play, SceneCmd* cmd) {
    s32 i;
    LightInfo* lightInfo = Lib_SegmentedToVirtual(cmd->lightList.segment);

    for (i = 0; i < cmd->lightList.num; i++) {
        LightContext_InsertLight(play, &play->lightCtx, lightInfo);
        lightInfo++;
    }
}

// SceneTableEntry Header Command 0x0D: Path List
void Scene_CommandPathList(PlayState* play, SceneCmd* cmd) {
    play->setupPathList = Lib_SegmentedToVirtual(cmd->pathList.segment);
}

// SceneTableEntry Header Command 0x0E: Transition Actor List
void Scene_CommandTransitionActorList(PlayState* play, SceneCmd* cmd) {
    play->transitionActors.count = cmd->transitionActorList.num;
    play->transitionActors.list = Lib_SegmentedToVirtual(cmd->transitionActorList.segment);
    MapDisp_InitTransitionActorData(play, play->transitionActors.count, play->transitionActors.list);
}

// Init function for the transition system.
void Scene_ResetTransitionActorList(GameState* state, TransitionActorList* transitionActors) {
    transitionActors->count = 0;
}

// SceneTableEntry Header Command 0x0F: Environment Light Settings List
void Scene_CommandEnvLightSettings(PlayState* play, SceneCmd* cmd) {
    play->envCtx.numLightSettings = cmd->lightSettingList.num;
    play->envCtx.lightSettingsList = Lib_SegmentedToVirtual(cmd->lightSettingList.segment);
}

/**
 * Loads different texture files for each region of the world.
 * These later are stored in segment 0x06, and used in maps.
 */
void Scene_LoadAreaTextures(PlayState* play, s32 fileIndex) {
    uintptr_t vromStart = sSceneTextureFiles[fileIndex].vromStart;
    size_t size = sSceneTextureFiles[fileIndex].vromEnd - vromStart;

    if (size != 0) {
        play->roomCtx.unk74 = THA_AllocTailAlign16(&play->state.tha, size);
        DmaMgr_RequestSync(play->roomCtx.unk74, vromStart, size);
    }
}

// SceneTableEntry Header Command 0x11: Skybox Settings
void Scene_CommandSkyboxSettings(PlayState* play, SceneCmd* cmd) {
    play->skyboxId = cmd->skyboxSettings.skyboxId & 3;
    play->envCtx.skyboxConfig = play->envCtx.changeSkyboxNextConfig = cmd->skyboxSettings.skyboxConfig;
    play->envCtx.lightMode = cmd->skyboxSettings.envLightMode;
    Scene_LoadAreaTextures(play, cmd->skyboxSettings.data1);
}

// SceneTableEntry Header Command 0x12: Skybox Disables
void Scene_CommandSkyboxDisables(PlayState* play, SceneCmd* cmd) {
    play->envCtx.skyboxDisabled = cmd->skyboxDisables.unk4;
    play->envCtx.sunDisabled = cmd->skyboxDisables.unk5;
}

// SceneTableEntry Header Command 0x10: Time Settings
void Scene_CommandTimeSettings(PlayState* play, SceneCmd* cmd) {
    if ((cmd->timeSettings.hour != 0xFF) && (cmd->timeSettings.min != 0xFF)) {
        gSaveContext.skyboxTime = gSaveContext.save.time =
            CLOCK_TIME_ALT2_F(cmd->timeSettings.hour, cmd->timeSettings.min);
    }

    if (cmd->timeSettings.timeSpeed != 0xFF) {
        play->envCtx.sceneTimeSpeed = cmd->timeSettings.timeSpeed;
    } else {
        play->envCtx.sceneTimeSpeed = 0;
    }

    // Increase time speed during first cycle
    if ((gSaveContext.save.saveInfo.inventory.items[SLOT_OCARINA] == ITEM_NONE) && (play->envCtx.sceneTimeSpeed != 0)) {
        play->envCtx.sceneTimeSpeed = 5;
    }

    if (gSaveContext.sunsSongState == SUNSSONG_INACTIVE) {
        R_TIME_SPEED = play->envCtx.sceneTimeSpeed;
    }

    play->envCtx.sunPos.x = -(Math_SinS(CURRENT_TIME - CLOCK_TIME(12, 0)) * 120.0f) * 25.0f;
    play->envCtx.sunPos.y = (Math_CosS(CURRENT_TIME - CLOCK_TIME(12, 0)) * 120.0f) * 25.0f;
    play->envCtx.sunPos.z = (Math_CosS(CURRENT_TIME - CLOCK_TIME(12, 0)) * 20.0f) * 25.0f;

    if ((play->envCtx.sceneTimeSpeed == 0) && (gSaveContext.save.cutsceneIndex < 0xFFF0)) {
        gSaveContext.skyboxTime = CURRENT_TIME;

        if ((gSaveContext.skyboxTime >= CLOCK_TIME(4, 0)) && (gSaveContext.skyboxTime < CLOCK_TIME(6, 30))) {
            gSaveContext.skyboxTime = CLOCK_TIME(5, 0);
        } else if ((gSaveContext.skyboxTime >= CLOCK_TIME(6, 30)) && (gSaveContext.skyboxTime < CLOCK_TIME(8, 0))) {
            gSaveContext.skyboxTime = CLOCK_TIME(8, 0);
        } else if ((gSaveContext.skyboxTime >= CLOCK_TIME(16, 0)) && (gSaveContext.skyboxTime < CLOCK_TIME(17, 0))) {
            gSaveContext.skyboxTime = CLOCK_TIME(17, 0);
        } else if ((gSaveContext.skyboxTime >= CLOCK_TIME(18, 0)) && (gSaveContext.skyboxTime < CLOCK_TIME(19, 0))) {
            gSaveContext.skyboxTime = CLOCK_TIME(19, 0);
        }
    }
}

// SceneTableEntry Header Command 0x05: Wind Settings
void Scene_CommandWindSettings(PlayState* play, SceneCmd* cmd) {
    s8 x = cmd->windSettings.x;
    s8 y = cmd->windSettings.y;
    s8 z = cmd->windSettings.z;

    play->envCtx.windDirection.x = x;
    play->envCtx.windDirection.y = y;
    play->envCtx.windDirection.z = z;
    play->envCtx.windSpeed = cmd->windSettings.speed;
}

// SceneTableEntry Header Command 0x13: Exit List
void Scene_CommandExitList(PlayState* play, SceneCmd* cmd) {
    play->setupExitList = Lib_SegmentedToVirtual(cmd->exitList.segment);
}

// SceneTableEntry Header Command 0x09: Undefined
void Scene_Command09(PlayState* play, SceneCmd* cmd) {
}

// SceneTableEntry Header Command 0x15: Sound Settings
void Scene_CommandSoundSettings(PlayState* play, SceneCmd* cmd) {
    play->sceneSequences.seqId = cmd->soundSettings.seqId;
    play->sceneSequences.ambienceId = cmd->soundSettings.ambienceId;

    if (gSaveContext.seqId == (u8)NA_BGM_DISABLED ||
        AudioSeq_GetActiveSeqId(SEQ_PLAYER_BGM_MAIN) == NA_BGM_FINAL_HOURS) {
        Audio_SetSpec(cmd->soundSettings.specId);
    }
}

// SceneTableEntry Header Command 0x16: Echo Setting
void Scene_CommandEchoSetting(PlayState* play, SceneCmd* cmd) {
    play->roomCtx.curRoom.echo = cmd->echoSettings.echo;
}

// SceneTableEntry Header Command 0x18: Alternate Header List
void Scene_CommandAltHeaderList(PlayState* play, SceneCmd* cmd) {
    if (gSaveContext.sceneLayer != 0) {
        SceneCmd* altHeader =
            ((SceneCmd**)Lib_SegmentedToVirtual(cmd->altHeaders.segment))[gSaveContext.sceneLayer - 1];

        if (altHeader != NULL) {
            Scene_ExecuteCommands(play, Lib_SegmentedToVirtual(altHeader));
            (cmd + 1)->base.code = SCENE_CMD_ID_END;
        }
    }
}

// SceneTableEntry Header Command 0x17: Cutscene Script List
void Scene_CommandCutsceneScriptList(PlayState* play, SceneCmd* cmd) {
    play->csCtx.scriptListCount = cmd->scriptList.scriptListCount;
    play->csCtx.scriptList = Lib_SegmentedToVirtual(cmd->scriptList.segment);
}

// SceneTableEntry Header Command 0x1B: Cutscene List
void Scene_CommandCutsceneList(PlayState* play, SceneCmd* cmd) {
    CutsceneManager_Init(play, Lib_SegmentedToVirtual(cmd->cutsceneList.segment), cmd->cutsceneList.num);
}

// SceneTableEntry Header Command 0x1C: Map Data
void Scene_CommandMapData(PlayState* play, SceneCmd* cmd) {
    MapDisp_Init(play);
    MapDisp_InitMapData(play, cmd->mapData.segment);
}

// SceneTableEntry Header Command 0x1D: Undefined
void Scene_Command1D(PlayState* play, SceneCmd* cmd) {
}

// SceneTableEntry Header Command 0x1E: Map Data Chests
void Scene_CommandMapDataChests(PlayState* play, SceneCmd* cmd) {
    MapDisp_InitChestData(play, cmd->mapDataChests.num, cmd->mapDataChests.segment);
}

// SceneTableEntry Header Command 0x19: Sets Region Visited Flag
void Scene_CommandSetRegionVisitedFlag(PlayState* play, SceneCmd* cmd) {
    s16 j = 0;
    s16 i = 0;

    while (true) {
        if (gSceneIdsPerRegion[i][j] == 0xFFFF) {
            i++;
            j = 0;

            if (i == REGION_MAX) {
                break;
            }
        }

        if (play->sceneId == gSceneIdsPerRegion[i][j]) {
            break;
        }

        j++;
    }

    if (i < REGION_MAX) {
        gSaveContext.save.saveInfo.regionsVisited =
            (gBitFlags[i] | gSaveContext.save.saveInfo.regionsVisited) | gSaveContext.save.saveInfo.regionsVisited;
    }
}

// SceneTableEntry Header Command 0x1A: Material Animations
void Scene_CommandAnimatedMaterials(PlayState* play, SceneCmd* cmd) {
    play->sceneMaterialAnims = Lib_SegmentedToVirtual(cmd->textureAnimations.segment);
}

/**
 * Sets the exit fade from the next entrance index.
 */
void Scene_SetExitFade(PlayState* play) {
    play->transitionType = Entrance_GetTransitionFlags(play->nextEntrance) & 0x7F;
}

void (*sSceneCmdHandlers[SCENE_CMD_MAX])(PlayState*, SceneCmd*) = {
    Scene_CommandSpawnList,            // SCENE_CMD_ID_SPAWN_LIST
    Scene_CommandActorList,            // SCENE_CMD_ID_ACTOR_LIST
    Scene_CommandActorCutsceneCamList, // SCENE_CMD_ID_ACTOR_CUTSCENE_CAM_LIST
    Scene_CommandCollisionHeader,      // SCENE_CMD_ID_COL_HEADER
    Scene_CommandRoomList,             // SCENE_CMD_ID_ROOM_LIST
    Scene_CommandWindSettings,         // SCENE_CMD_ID_WIND_SETTINGS
    Scene_CommandEntranceList,         // SCENE_CMD_ID_ENTRANCE_LIST
    Scene_CommandSpecialFiles,         // SCENE_CMD_ID_SPECIAL_FILES
    Scene_CommandRoomBehavior,         // SCENE_CMD_ID_ROOM_BEHAVIOR
    Scene_Command09,                   // SCENE_CMD_ID_UNK_09
    Scene_CommandMesh,                 // SCENE_CMD_ID_ROOM_SHAPE
    Scene_CommandObjectList,           // SCENE_CMD_ID_OBJECT_LIST
    Scene_CommandLightList,            // SCENE_CMD_ID_LIGHT_LIST
    Scene_CommandPathList,             // SCENE_CMD_ID_PATH_LIST
    Scene_CommandTransitionActorList,  // SCENE_CMD_ID_TRANSI_ACTOR_LIST
    Scene_CommandEnvLightSettings,     // SCENE_CMD_ID_ENV_LIGHT_SETTINGS
    Scene_CommandTimeSettings,         // SCENE_CMD_ID_TIME_SETTINGS
    Scene_CommandSkyboxSettings,       // SCENE_CMD_ID_SKYBOX_SETTINGS
    Scene_CommandSkyboxDisables,       // SCENE_CMD_ID_SKYBOX_DISABLES
    Scene_CommandExitList,             // SCENE_CMD_ID_EXIT_LIST
    NULL,                              // SCENE_CMD_ID_END
    Scene_CommandSoundSettings,        // SCENE_CMD_ID_SOUND_SETTINGS
    Scene_CommandEchoSetting,          // SCENE_CMD_ID_ECHO_SETTINGS
    Scene_CommandCutsceneScriptList,   // SCENE_CMD_ID_CUTSCENE_SCRIPT_LIST
    Scene_CommandAltHeaderList,        // SCENE_CMD_ID_ALTERNATE_HEADER_LIST
    Scene_CommandSetRegionVisitedFlag, // SCENE_CMD_ID_SET_REGION_VISITED
    Scene_CommandAnimatedMaterials,    // SCENE_CMD_ID_ANIMATED_MATERIAL_LIST
    Scene_CommandCutsceneList,         // SCENE_CMD_ID_ACTOR_CUTSCENE_LIST
    Scene_CommandMapData,              // SCENE_CMD_ID_MAP_DATA
    Scene_Command1D,                   // SCENE_CMD_ID_UNUSED_1D
    Scene_CommandMapDataChests,        // SCENE_CMD_ID_MAP_DATA_CHESTS
};

/**
 * Executes all of the commands in a scene or room header.
 */
s32 Scene_ExecuteCommands(PlayState* play, SceneCmd* sceneCmd) {
    u32 cmdId;

    while (true) {
        cmdId = sceneCmd->base.code;

        if (cmdId == SCENE_CMD_ID_END) {
            break;
        }

        if (cmdId < SCENE_CMD_MAX) {
            sSceneCmdHandlers[cmdId](play, sceneCmd);
        }

        sceneCmd++;
    }

    return 0;
}

/**
 * Creates an entrance from the scene, spawn, and layer.
 */
u16 Entrance_Create(s32 scene, s32 spawn, s32 layer) {
    return (scene << 9) | (spawn << 4) | layer;
}

/**
 * Creates an layer 0 entrance from the current entrance and the given spawn.
 */
u16 Entrance_CreateFromSpawn(s32 spawn) {
    return Entrance_Create((u32)gSaveContext.save.entrance >> 9, spawn, 0);
}
