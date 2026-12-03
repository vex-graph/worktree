/**
 * Created by Vex on 11/2/26.
 * this is for hotcwap designing process
 *
 * ============================================================================
 * ;;DEFINITION: THE HOST / OPENER (main.c)
 * ============================================================================
 * The frozen app shell. It boots, mounts the Manifest install ladder, owns the
 * OS Frame and Application lifetime, binds the hotcwap reloader, and never
 * draws a pixel. Everything visible lives in the reloadable module (app-main.c)
 * and is resolved through app_contract.h (`App_attach`, `App_frame`,
 * `App_detach`).
 *
 * ;;OVERVIEW: LIFECYCLE & RELOAD DISPATCH
 * ============================================================================
 * `Host` holds the loader handle (`HotModule`), window (`Frame`), `Application`,
 * module scene handle, and resolved function pointers (`hostAttach`). On hot
 * reload (`hostReload`), it calls the outgoing module's `App_detach`, clears
 * Frame panels via `Frame_removePanels`, and re-attaches the new image.
 *
 * Boot order (bottom-up):  manifest  to  loader  to  window  to  application  to  run.
 * Teardown order (top-down): module detach  to  frame  to  application  to  loader.
 * ============================================================================
 */

#include "vex.h"
#include "main.h"
#include "hotcwap/manifest.h"

#include <stdio.h>
#include <time.h>

/** The manifest library key this host hosts, and the bundled first-run payload. */
#define APP_LIBRARY "gallery"
#define APP_TITLE "Gallery"
#define APP_WIDTH 1160
#define APP_HEIGHT 430
#define APP_BUNDLED "bundled/" APP_LIBRARY



static inline HotModule *Host_hot(const Host *self)
{
    return (*self).hot;
}
static inline Frame Host_frame(const Host *self)
{
    return (*self).frame;
}
static inline AppScene *Host_scene(const Host *self)
{
    return (*self).scene;
}
static inline fn Host_setScene(Host *self, AppScene *scene)
{
    (*self).scene = scene;
}
static inline AppAttachFn Host_attach(const Host *self)
{
    return (*self).attach;
}
static inline fn Host_setAttach(Host *self, AppAttachFn attach)
{
    (*self).attach = attach;
}
static inline AppFrameFn Host_frameFn(const Host *self)
{
    return (*self).frameFn;
}
static inline fn Host_setFrameFn(Host *self, AppFrameFn frameFn)
{
    (*self).frameFn = frameFn;
}
static inline AppDetachFn Host_detach(const Host *self)
{
    return (*self).detach;
}
static inline fn Host_setDetach(Host *self, AppDetachFn detach)
{
    (*self).detach = detach;
}

/** Monotonic seconds for the module's per-frame clock (never a frame count). */
static d64 hostNow() {
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (d64) ts.tv_sec + (d64) ts.tv_nsec / 1e9;
}

/**
 * Re-resolve the module's entry points and rebuild the scene. Runs after the
 * first load and again after every successful swap.
 */
static fn hostAttach(Host *host) {
    Host_setAttach(host, (AppAttachFn) Hot_getSymbol(Host_hot(host), "App_attach"));
    Host_setFrameFn(host, (AppFrameFn) Hot_getSymbol(Host_hot(host), "App_frame"));
    Host_setDetach(host, (AppDetachFn) Hot_getSymbol(Host_hot(host), "App_detach"));
    if (Host_attach(host))
        Host_setScene(host, Host_attach(host)(Host_frame(host)));
}

/**
 * Hot-reload notification. The outgoing image is still mapped in the retire
 * ring, so calling the OLD detach here is safe; then the new image rebuilds.
 */
static fn hostReload(Application app, u32 loaded, any userdata) {
    (discard) app;
    (discard) loaded;
    Host *host = userdata;
    if (Host_detach(host))
        Host_detach(host)(Host_scene(host));
    Frame_removePanels(Host_frame(host));
    Host_setScene(host, nullptr);
    hostAttach(host);
}

/** One frame: hand the clock to the module, which owns all drawing. */
static fn hostTick(Application app, any userdata) {
    (discard) app;
    Host *host = userdata;
    if (Host_frameFn(host) && Host_scene(host))
        Host_frameFn(host)(Host_scene(host), hostNow());
}

i32 main() {
    if (!MANIFEST(MANIFEST_APP_DATA, "vexgraph", APP_LIBRARY))
        return 1;
    if (!MANIFEST_LIBRARY(APP_LIBRARY, (string) nullptr) || !MANIFEST_ENSURE())
        return 1;
    if (MANIFEST_IS_FIRST_RUN() && !MANIFEST_REFLECT(APP_LIBRARY, APP_BUNDLED))
        return 1;

    Host host = {0};
    host.hot = Hot_init(APP_LIBRARY);
    if (!host.hot)
        return 1;

    host.frame = Frame(APP_TITLE, APP_WIDTH, APP_HEIGHT);
    if (!host.frame.pointer) {
        Hot_shutdown(host.hot);
        return 1;
    }

    host.app = Application(APP_TITLE);
    if (!host.app.pointer) {
        Frame_destroy(&host.frame);
        Hot_shutdown(host.hot);
        return 1;
    }

    Application_setHot(host.app, host.hot);
    Application_setHotPoll(host.app, (AppHotPollFn) Hot_poll);
    Application_onHotReload(host.app, hostReload, &host);

    u32 loaded = 0;
    if (Hot_poll(host.hot, &loaded) != HOT_OK) {
        Frame_destroy(&host.frame);
        Hot_shutdown(host.hot);
        return 1;
    }
    hostAttach(&host);
    if (!host.attach || !host.frameFn) {
        Frame_destroy(&host.frame);
        Hot_shutdown(host.hot);
        return 1;
    }
    if (!Application_addPollEvent(host.app, hostTick, &host)) {
        Frame_destroy(&host.frame);
        Hot_shutdown(host.hot);
        return 1;
    }

    Application_start(host.app);

    if (host.detach)
        host.detach(host.scene);
    Frame_destroy(&host.frame);
    Application_free(&host.app);
    Hot_shutdown(host.hot);
    return 0;
}
