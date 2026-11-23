#ifndef VEX_TEST_MAIN_H
#define VEX_TEST_MAIN_H

#include "vex.h"
#include "app_contract.h"
#include "hotcwap/hot.h"
#include "darling/frame/frame.h"
#include "lifetime/core/application.h"

/**
 * Host runtime state kept between frames without file-scope globals.
 * HotModule *hot - active hot-reload module loader handle
 * Frame *frame - owned OS presentation frame
 * Application *app - owned host application loop
 * AppScene *scene - active reloadable module scene handle
 * AppAttachFn attach - resolved App_attach entry point
 * AppFrameFn frameFn - resolved App_frame entry point
 * AppDetachFn detach - resolved App_detach entry point
 */
typedef struct Host {
    HotModule *hot;
    Frame *frame;
    Application *app;
    AppScene *scene;
    AppAttachFn attach;
    AppFrameFn frameFn;
    AppDetachFn detach;
} Host;

#endif
