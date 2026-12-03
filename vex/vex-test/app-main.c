/**
 * Created by Vex on 11/2/26.
 * this is another main for hotloading process that needs to be inserted into an executable to be replaced easily
 *
 * ============================================================================
 * ;;DEFINITION: THE RELOADABLE APPLICATION (app-main.c)
 * ============================================================================
 * Compiled to a `.dylib` (type: "module") and swapped in place by hotcwap.
 * It owns the app's BEHAVIOR and its small logical state (`s_scene`); it never
 * owns the process, the OS window, or the Frame. The host (main.c) calls into
 * this file only through app_contract.h:
 *
 * App_attach(frame)   to  build the panel tree into the host's frame
 * App_frame(scene, t) to  advance one frame (draw is the frame's job)
 * App_detach(scene)   to  drop references before the image is unloaded
 *
 * ;;OVERVIEW: OWNERSHIP & SWAP CONTRACT
 * ============================================================================
 * Panels attached with Frame_add are OWNED by the Frame (darling, core role).
 * App_detach therefore never frees them: it only forgets them via sceneForget,
 * and the host's Frame_removePanels is what actually releases them.
 *
 * Static storage (`AppScene s_scene`) holds borrowed Frame/Panel handles plus
 * v2 state (`pulseBias`, `selected`, `phase`). Swap exports read by hotcwap:
 * Hot_init_module / Hot_shutdown_module
 * Hot_getExports                   to  static trampoline export table
 * Hot_save / Hot_restore           to  v1/v2 logical state serialization
 * Hot_migrate / Hot_manifest       to  v1  to  v2 promotion and descriptor
 * ============================================================================
 */

#include "vex.h"
#include "app_contract.h"
#include "re/primitive/vex-string.h"

#include "c23/overload.h"
#include "frame/frame.h"
#include "panel/panel.h"

#include <math.h>
#include <string.h>

/**
 * following the directory going forward:
 * worktree > organization > repository > <directory tree> > file
 *
 * This module may include downward only (R4 darling, R3 graphvex). It must not
 * include lifetime/hotcwap headers: the host owns those, and the module is
 * linked with -undefined dynamic_lookup so it borrows them at load time rather
 * than building a second copy (Compose down, never rebuild / no shadow owners).
 */

/**
 * ── state schema ────────────────────────────────────────────────────────────
 * v2: magic + schema + pulseBias + selected. 16 bytes, fixed, POD only.
 * No pointer ever enters this blob: a pointer into the old image is exactly what
 * a swap must not preserve.
 */
#define APP_SCHEMA_MAGIC 0x56455841u /** "VEXA" */
#define APP_SCHEMA_VERSION 2u
#define APP_STATE_SIZE 16u
#define APP_STATE_V1_SIZE 12u
#define APP_LEGACY_VERSION "1.0.0"

#define APP_CARD_COUNT 3
#define APP_CARD_WIDTH 320.0f
#define APP_CARD_HEIGHT 200.0f
#define APP_CARD_GAP 24.0f

/**
 * Module-owned scene state, one per generation.
 * Static storage keeps the hot path allocation-free; the host holds this
 * pointer only between App_attach and App_detach.
 * Frame *frame - borrowed host-owned frame
 * Panel *cards[APP_CARD_COUNT] - borrowed cards owned by frame after Frame_add
 * u32 cardCount - number of attached cards
 * f32 pulseBias - animation bias surviving a hot swap
 * i32 selected - selected card index surviving a hot swap
 * f32 phase - frame-local animation phase reset on swap
 */
struct AppScene {
    Frame frame;
    Panel cards[APP_CARD_COUNT];
    u32 cardCount;
    f32 pulseBias;
    i32 selected;
    f32 phase;
};

static struct AppScene s_scene;

static inline Frame AppScene_frame(const struct AppScene *self)
{
    return (*self).frame;
}
static inline fn AppScene_setFrame(struct AppScene *self, Frame frame)
{
    (*self).frame = frame;
}
static inline Panel AppScene_cards(const struct AppScene *self, u32 index)
{
    return (*self).cards[index];
}
static inline fn AppScene_setCards(struct AppScene *self, u32 index, Panel card)
{
    (*self).cards[index] = card;
}
static inline u32 AppScene_cardCount(const struct AppScene *self)
{
    return (*self).cardCount;
}
static inline fn AppScene_setCardCount(struct AppScene *self, u32 count)
{
    (*self).cardCount = count;
}
static inline f32 AppScene_pulseBias(const struct AppScene *self)
{
    return (*self).pulseBias;
}
static inline i32 AppScene_selected(const struct AppScene *self)
{
    return (*self).selected;
}
static inline f32 AppScene_phase(const struct AppScene *self)
{
    return (*self).phase;
}
static inline fn AppScene_setPhase(struct AppScene *self, f32 phase)
{
    (*self).phase = phase;
}

/** ── palette ───────────────────────────────────────────────────────────────── */
static const u32 s_cardColor[APP_CARD_COUNT] = {
    0x5EA0DCFFu,
    0xDC8C60FFu,
    0x78C896FFu,
};

/** CORE FUNCTIONS (PUBLIC & PRIVATE) */

/** Drops the module's references to panels the host frame owns. Never frees. */
static fn sceneForget(struct AppScene *scene) {
    for (u32 i = 0; i < APP_CARD_COUNT; i++)
        AppScene_setCards(scene, i, Panel_zero());
    AppScene_setCardCount(scene, 0);
    AppScene_setFrame(scene, Frame_zero());
}

/** ── the app contract ──────────────────────────────────────────────────────── */

/** Builds the card row into the host-owned frame and returns the scene. */
AppScene *App_attach(Frame frame) {
    if (!frame.pointer) 
        return nullptr;

    struct AppScene *self = &s_scene;

    sceneForget(self);

    AppScene_setFrame(self, frame);

    Rect root = Frame_root(frame);

    f32 rowWidth = APP_CARD_COUNT * APP_CARD_WIDTH + (APP_CARD_COUNT - 1) * APP_CARD_GAP;

    f32 startX = (root.width - rowWidth) * 0.5f;

    f32 y = (root.height - APP_CARD_HEIGHT) * 0.5f;

    for (u32 i = 0; i < APP_CARD_COUNT; i++) {
        Panel card = Panel(APP_CARD_WIDTH, APP_CARD_HEIGHT);

        if (!card.pointer) {
            sceneForget(self);

            return nullptr;
        }

        Panel_setAnchor(card, PART_TOP_LEFT);

        Panel_setLocation(card, startX + (f32) i * (APP_CARD_WIDTH + APP_CARD_GAP), y);

        Panel_setRadius(card, 18.0f);

        Panel_setBackground(card, s_cardColor[i]);

        Panel_setShadow(card, 0.0f, 8.0f, 24.0f, ColorRGBA_pack(0u, 0u, 0u, 90u));

        if (!Frame_add(frame, card)) {
            Panel_destroy(&card);

            sceneForget(self);

            return nullptr;
        }
        AppScene_setCards(self, i, card);
    }

    AppScene_setCardCount(self, APP_CARD_COUNT);

    Frame_invalidate(frame);

    return &s_scene;
}

/** Advances one frame: the card row breathes, the selected card lifts. */
fn App_frame(AppScene *scene, d64 nowSeconds) {
    if (!scene || !AppScene_frame(scene).pointer) 
        return;

    AppScene_setPhase(scene, (f32) nowSeconds + AppScene_pulseBias(scene));

    f32 pulse = 0.5f + 0.5f * sinf(AppScene_phase(scene) * 6.28318530718f);

    for (u32 i = 0; i < AppScene_cardCount(scene); i++) {
        Panel card = AppScene_cards(scene, i);

        if (!card.pointer) 
            continue;

        bool selected = (i32) i == AppScene_selected(scene);

        f32 grow = selected ? 1.0f + 0.06f * pulse : 1.0f;

        Panel_setSize(card, APP_CARD_WIDTH * grow, APP_CARD_HEIGHT * grow);
    }

    Frame_invalidate(AppScene_frame(scene));
}

/** Drops module references; the frame still owns (and later frees) the panels. */
fn App_detach(AppScene *scene) {
    if (!scene) 
        return;

    sceneForget(scene);
}

/** ── loader exports ────────────────────────────────────────────────────────── */

/** Module initialization export (the loader reaches App_attach for real work). */
bool Hot_init_module() {
    s_scene.pulseBias = 0.0f;

    s_scene.selected = 0;

    s_scene.phase = 0.0f;

    sceneForget(&s_scene);

    return true;
}

/** Last call before dlclose: the frame has already released its own panels. */
fn Hot_shutdown_module() {
    sceneForget(&s_scene);
}

/** Writes the v2 logical state blob. Plain values only. */
bool Hot_save(any buf, bytes cap, bytes *outLen) {
    if (!buf || !outLen || cap < APP_STATE_SIZE) 
        return false;

    u8 *b = buf;

    const u32 magic = APP_SCHEMA_MAGIC;

    const u32 schema = APP_SCHEMA_VERSION;

    memcpy(b, &magic, 4);

    memcpy(b + 4, &schema, 4);

    memcpy(b + 8, &s_scene.pulseBias, 4);

    memcpy(b + 12, &s_scene.selected, 4);

    (*outLen) = APP_STATE_SIZE;

    return true;
}

/** Restores a v2 blob, or a v1 legacy blob promoted in place. */
bool Hot_restore(const_any buf, bytes len) {
    if (!buf) 
        return false;

    const u8 *b = buf;

    if (len == APP_STATE_V1_SIZE) {
        memcpy(&s_scene.pulseBias, b, 4);

        memcpy(&s_scene.selected, b + 4, 4);

        return true;
    }

    if (len != APP_STATE_SIZE) 
        return false;

    u32 magic = 0;

    u32 schema = 0;

    memcpy(&magic, b, 4);

    memcpy(&schema, b + 4, 4);

    if (magic != APP_SCHEMA_MAGIC || schema != APP_SCHEMA_VERSION) 
        return false;

    memcpy(&s_scene.pulseBias, b + 8, 4);

    memcpy(&s_scene.selected, b + 12, 4);

    return true;
}

/** Converts a supported legacy blob to the v2 layout, or copies a fitting one. */
bool Hot_migrate(string oldVersion, const_any oldBuf, bytes oldLen,
                 any newBuf, bytes newCap, bytes *outLen) {
    if (!oldVersion || !oldBuf || !newBuf || !outLen || newCap < APP_STATE_SIZE) 
        return false;

    const u32 magic = APP_SCHEMA_MAGIC;

    const u32 schema = APP_SCHEMA_VERSION;

    if (string_compare(oldVersion, APP_LEGACY_VERSION) == 0 && oldLen == APP_STATE_V1_SIZE) {
        memcpy(newBuf, &magic, 4);

        memcpy((u8*) newBuf + 4, &schema, 4);

        memcpy((u8*) newBuf + 8, oldBuf, APP_STATE_V1_SIZE);

        (*outLen) = APP_STATE_SIZE;

        return true;
    }

    if (oldLen > newCap) 
        return false;

    memcpy(newBuf, oldBuf, oldLen);

    (*outLen) = oldLen;

    return true;
}

/** Static descriptor of this module (name, schema, exports, dependencies). */
string Hot_manifest() {
    return "{\"name\": \"gallery_app\", \"version\": \"2.0.0\", "
           "\"type_ids\": [{\"name\": \"GalleryState\", \"value\": 3}], "
           "\"exports\": [\"App_attach\", \"App_frame\", \"App_detach\", "
           "\"Hot_init_module\", \"Hot_shutdown_module\", "
           "\"Hot_save\", \"Hot_restore\", \"Hot_migrate\", "
           "\"Hot_getExports\"], "
           "\"dependencies\": []}";
}



static const HotModuleExport s_exports[] = {
    { "App_attach",           (any) App_attach },
    { "App_frame",            (any) App_frame },
    { "App_detach",           (any) App_detach },
    { "Hot_init_module",      (any) Hot_init_module },
    { "Hot_shutdown_module",  (any) Hot_shutdown_module },
    { "Hot_save",             (any) Hot_save },
    { "Hot_restore",          (any) Hot_restore },
    { "Hot_migrate",          (any) Hot_migrate },
};

/** Returns this module's static trampoline export table and optional row count. */
const_any Hot_getExports(u32 *outCount) {
    if (outCount) 
        (*outCount) = (u32) (sizeof s_exports / sizeof s_exports[0]);

    return s_exports;
}
