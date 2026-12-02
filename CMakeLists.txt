cmake_minimum_required(VERSION 3.24)

# ============================================================================
# VEXGRAPH WORKSPACE CMAKE, Per-repo libraries + runnable main() executables
# ============================================================================
# Owns IDE/LSP indexing (compile_commands.json, symbols, inlay hints) AND
# builds real runnable executables for every C/ObjC file that defines main().
#
# Key invariants:
# - Project include roots use -iquote (never -I) so repo subdirectories like
#   vexspoke/math, vexspoke/time, vexspoke/security never shadow libc/POSIX
#   (<math.h>, <time.h>) or case-insensitive macOS frameworks (<Security/...>).
# - Each repository is its own STATIC library with repo-scoped include roots
#   and an explicit dependency DAG, eliminating cross-repo header collisions
#   (sesh/lang/workspace.h vs b/adapters/lang/workspace.h,
#    lifetime/capability/capability.h vs graphvex/api_old/capability/capability.h,
#    vexspoke/thread/vexspoke_thread.h vs re/thread/re_thread.h (resolved),
#    graphvex/api vs graphvex/api_old).
# - Rust (rangoon at worktree/rust) is currently shadowed/unused by the C23
#   runtime; only darkbase/engine/store/store.c still references its C ABI
#   headers (rust/include).
# ============================================================================

project(vex-lib LANGUAGES C)
enable_testing()

set(CMAKE_C_STANDARD 23)
set(CMAKE_C_STANDARD_REQUIRED YES)
set(CMAKE_C_EXTENSIONS YES)
set(CMAKE_EXPORT_COMPILE_COMMANDS ON)
if(NOT WIN32)
    set(CMAKE_POSITION_INDEPENDENT_CODE ON)
endif()

if(NOT CMAKE_BUILD_TYPE)
    set(CMAKE_BUILD_TYPE Debug CACHE STRING "Build type" FORCE)
endif()

if(APPLE)
    if(CMAKE_SYSTEM_PROCESSOR MATCHES "^(arm64|aarch64)$")
        set(CMAKE_OSX_ARCHITECTURES arm64 CACHE STRING "Native architecture")
        set(CMAKE_OSX_DEPLOYMENT_TARGET 14.0 CACHE STRING "Supported macOS floor")
    else()
        set(CMAKE_OSX_ARCHITECTURES x86_64 CACHE STRING "Native architecture")
        set(CMAKE_OSX_DEPLOYMENT_TARGET 13.0 CACHE STRING "Supported macOS floor")
    endif()
    enable_language(OBJC)
    set(CMAKE_OBJC_STANDARD 23)
    set(CMAKE_OBJC_STANDARD_REQUIRED YES)
    set(CMAKE_OBJC_EXTENSIONS YES)
endif()

get_filename_component(VEXGRAPH_ROOT "${CMAKE_CURRENT_SOURCE_DIR}" ABSOLUTE)
if(NOT IS_DIRECTORY "${VEXGRAPH_ROOT}/vex")
    message(FATAL_ERROR "vexgraph CMake: ${VEXGRAPH_ROOT} has no `vex/` tree.")
endif()

set(VEXGRAPH_VEXC_ROOT "${VEXGRAPH_ROOT}/lib")
set(VEXGRAPH_RANGOON_ROOT "${VEXGRAPH_ROOT}/rust")

# Discover Clang resource headers for IDE clangd bundles that omit them.
set(VEXGRAPH_COMPILER_HEADERS "")
if(CMAKE_C_COMPILER_ID MATCHES "Clang")
    execute_process(COMMAND "${CMAKE_C_COMPILER}" -print-resource-dir
        OUTPUT_VARIABLE compiler_resource OUTPUT_STRIP_TRAILING_WHITESPACE
        RESULT_VARIABLE resource_result)
    if(resource_result EQUAL 0 AND EXISTS "${compiler_resource}/include/stddef.h")
        set(VEXGRAPH_COMPILER_HEADERS "${compiler_resource}/include")
    endif()
endif()

# Common compile flags shared by every target (INTERFACE library).
add_library(vex_common_flags INTERFACE)
target_compile_options(vex_common_flags INTERFACE -std=gnu23 -Wall -Wextra)
if(VEXGRAPH_COMPILER_HEADERS)
    target_compile_options(vex_common_flags INTERFACE -isystem "${VEXGRAPH_COMPILER_HEADERS}")
endif()
if(APPLE AND CMAKE_SYSTEM_PROCESSOR MATCHES "^(arm64|aarch64)$")
    target_compile_options(vex_common_flags INTERFACE -mcpu=apple-m1)
endif()
if(UNIX)
    target_link_libraries(vex_common_flags INTERFACE m pthread dl)
elseif(WIN32)
    find_library(WINPTHREAD_LIB NAMES pthread)
    target_link_libraries(vex_common_flags INTERFACE
        ws2_32 bcrypt advapi32 user32 gdi32 ole32 shell32 dwmapi shlwapi iphlpapi psapi winmm)
    if(WINPTHREAD_LIB)
        target_link_libraries(vex_common_flags INTERFACE "${WINPTHREAD_LIB}")
    endif()
endif()

# Optional platform libraries (curses, Vulkan for legacy api_old/darling).
find_library(CURSES_LIB NAMES ncurses curses)
find_path(VULKAN_INCLUDE_DIR vulkan/vulkan.h PATHS /opt/homebrew/include /usr/local/include)
find_library(VULKAN_LIB NAMES vulkan PATHS /opt/homebrew/lib /usr/local/lib)

# Shadowed Rust crate (rangoon): checked only for darkbase/engine/store.
find_library(RANGOON_STATIC_LIB NAMES rangoon
    PATHS "${VEXGRAPH_RANGOON_ROOT}/target/release" "${VEXGRAPH_RANGOON_ROOT}/target/debug"
    NO_DEFAULT_PATH)
if(NOT RANGOON_STATIC_LIB)
    message(STATUS "vexgraph: rust (rangoon) is shadowed/not built; darkbase/store executables will skip linking re_gmap_*")
endif()

# Helper: append -iquote <dir> (PUBLIC or PRIVATE) so project headers never shadow <...> system/framework headers.
function(vex_iquote target scope)
    foreach(dir IN LISTS ARGN)
        if(IS_DIRECTORY "${dir}")
            target_compile_options(${target} ${scope} "SHELL:-iquote \"${dir}\"")
        endif()
    endforeach()
endfunction()

# Helper: detect whether a C/ObjC file defines main(...).
function(vex_file_has_main filepath out_var)
    file(STRINGS "${filepath}" _main_hits
        REGEX "^[ \t]*(int|i32|fn|void|signed)[ \t]+main[ \t]*\\(")
    if(_main_hits)
        set(${out_var} TRUE PARENT_SCOPE)
    else()
        set(${out_var} FALSE PARENT_SCOPE)
    endif()
endfunction()

# Helper: derive a unique, clean CMake target name from a source path relative to VEXGRAPH_ROOT.
function(vex_target_name_for_file filepath out_var)
    file(RELATIVE_PATH _rel "${VEXGRAPH_ROOT}" "${filepath}")
    string(REGEX REPLACE "^vex/" "" _rel "${_rel}")
    string(REGEX REPLACE "\\.[^.]+$" "" _rel "${_rel}")
    string(REGEX REPLACE "[^A-Za-z0-9_]+" "_" _name "${_rel}")
    if(TARGET "${_name}")
        set(_name "${_name}_bin")
    endif()
    set(${out_var} "${_name}" PARENT_SCOPE)
endfunction()

# Helper: declare a repository STATIC library + runnable executables for every main() file in it.
# Usage:
#   vex_add_repo(
#     NAME <lib_target>
#     DIR <abs_repo_dir>
#     [EXTRA_INCLUDE_DIRS <dir>...]
#     [DEPS <target>...]
#     [TEST_DEPS <target>...]
#     [TEST_INCLUDE_DIRS <dir>...]
#     [TEST_EXTRA_SOURCES <file>...]
#     [EXCLUDE_REGEX <regex>...]
#     [FRAMEWORKS <fw>...]
#     [MRC_FILES <file>...]
#     [NO_ARC]
#     [SKIP_LINK_EXECUTABLES]
#   )
set(VEXGRAPH_ALL_EXES "" CACHE INTERNAL "All runnable executable targets")
set(VEXGRAPH_INDEX_EXTRAS "" CACHE INTERNAL "Non-main fixture/helper sources kept indexed for LSP")

function(vex_add_repo)
    set(options NO_ARC SKIP_LINK_EXECUTABLES)
    set(oneValueArgs NAME DIR)
    set(multiValueArgs EXTRA_INCLUDE_DIRS DEPS TEST_DEPS TEST_INCLUDE_DIRS TEST_EXTRA_SOURCES EXCLUDE_REGEX FRAMEWORKS MRC_FILES)
    cmake_parse_arguments(R "${options}" "${oneValueArgs}" "${multiValueArgs}" ${ARGN})

    if(NOT IS_DIRECTORY "${R_DIR}")
        add_library(${R_NAME} INTERFACE)
        target_link_libraries(${R_NAME} INTERFACE vex_common_flags ${R_DEPS})
        return()
    endif()

    if(APPLE)
        file(GLOB_RECURSE _all_srcs CONFIGURE_DEPENDS "${R_DIR}/*.c" "${R_DIR}/*.m")
    else()
        file(GLOB_RECURSE _all_srcs CONFIGURE_DEPENDS "${R_DIR}/*.c")
    endif()
    file(GLOB_RECURSE _all_hdrs CONFIGURE_DEPENDS "${R_DIR}/*.h")
    list(FILTER _all_srcs EXCLUDE REGEX "/(\\.b|\\.git|CMakeFiles|cmake-build[^/]*|target)/")
    list(FILTER _all_hdrs EXCLUDE REGEX "/(\\.b|\\.git|CMakeFiles|cmake-build[^/]*|target)/")
    foreach(_ex IN LISTS R_EXCLUDE_REGEX)
        list(FILTER _all_srcs EXCLUDE REGEX "${_ex}")
        list(FILTER _all_hdrs EXCLUDE REGEX "${_ex}")
    endforeach()

    set(_lib_hdrs "")
    set(_test_hdrs "")
    foreach(_h IN LISTS _all_hdrs)
        if(_h MATCHES "/(test|tests|example|fixtures)/")
            list(APPEND _test_hdrs "${_h}")
        else()
            list(APPEND _lib_hdrs "${_h}")
        endif()
    endforeach()

    # Apply ARC vs MRC per .m source file.
    if(APPLE)
        foreach(_f IN LISTS _all_srcs)
            if(_f MATCHES "\\.m$")
                set(_is_mrc FALSE)
                if(R_NO_ARC)
                    set(_is_mrc TRUE)
                else()
                    foreach(_mf IN LISTS R_MRC_FILES)
                        if("${_f}" STREQUAL "${_mf}")
                            set(_is_mrc TRUE)
                        endif()
                    endforeach()
                endif()
                if(_is_mrc)
                    set_source_files_properties("${_f}" PROPERTIES COMPILE_OPTIONS "-fno-objc-arc")
                else()
                    set_source_files_properties("${_f}" PROPERTIES COMPILE_OPTIONS "-fobjc-arc")
                endif()
            endif()
        endforeach()
    endif()

    set(_lib_srcs "")
    set(_exe_srcs "")
    set(_fixture_srcs "")

    foreach(_f IN LISTS _all_srcs)
        vex_file_has_main("${_f}" _has_main)
        if(_has_main)
            list(APPEND _exe_srcs "${_f}")
        elseif(_f MATCHES "/(test|tests|example|fixtures)/")
            list(APPEND _fixture_srcs "${_f}")
        else()
            list(APPEND _lib_srcs "${_f}")
        endif()
    endforeach()

    # Create STATIC or INTERFACE library for the repo (include headers so IDEs index every .h).
    if(_lib_srcs)
        add_library(${R_NAME} STATIC ${_lib_srcs} ${_lib_hdrs})
        set_target_properties(${R_NAME} PROPERTIES LINKER_LANGUAGE C)
        target_link_libraries(${R_NAME} PUBLIC vex_common_flags ${R_DEPS})
    else()
        add_library(${R_NAME} INTERFACE)
        if(_lib_hdrs)
            target_sources(${R_NAME} INTERFACE ${_lib_hdrs})
        endif()
        target_link_libraries(${R_NAME} INTERFACE vex_common_flags ${R_DEPS})
    endif()

    set(_scope PUBLIC)
    if(NOT _lib_srcs)
        set(_scope INTERFACE)
    endif()

    vex_iquote(${R_NAME} ${_scope} "${R_DIR}" ${R_EXTRA_INCLUDE_DIRS})

    if(APPLE AND R_FRAMEWORKS)
        foreach(_fw IN LISTS R_FRAMEWORKS)
            target_link_libraries(${R_NAME} ${_scope} "-framework ${_fw}")
        endforeach()
    endif()

    # Create a runnable executable for every file containing main().
    foreach(_main_file IN LISTS _exe_srcs)
        vex_target_name_for_file("${_main_file}" _exe_name)
        set(_extra_for_exe "")
        if(_main_file MATCHES "/(test|tests)/")
            set(_extra_for_exe ${R_TEST_EXTRA_SOURCES})
        endif()
        if(R_SKIP_LINK_EXECUTABLES)
            add_library(${_exe_name}_obj OBJECT EXCLUDE_FROM_ALL "${_main_file}")
            target_link_libraries(${_exe_name}_obj PRIVATE ${R_NAME} ${R_TEST_DEPS})
            vex_iquote(${_exe_name}_obj PRIVATE "${R_DIR}" ${R_EXTRA_INCLUDE_DIRS} ${R_TEST_INCLUDE_DIRS} "${VEXGRAPH_VEXC_ROOT}/debug")
        else()
            add_executable(${_exe_name} "${_main_file}" ${_extra_for_exe})
            set_target_properties(${_exe_name} PROPERTIES LINKER_LANGUAGE C)
            target_link_libraries(${_exe_name} PRIVATE ${R_NAME} ${R_TEST_DEPS})
            vex_iquote(${_exe_name} PRIVATE "${R_DIR}" ${R_EXTRA_INCLUDE_DIRS} ${R_TEST_INCLUDE_DIRS} "${VEXGRAPH_VEXC_ROOT}/debug")
            if(_main_file MATCHES "/(test|tests)/" AND NOT _main_file MATCHES "_manual_test\\.c$")
                add_test(NAME "${_exe_name}" COMMAND $<TARGET_FILE:${_exe_name}>)
            endif()
            set(_all_exes "${VEXGRAPH_ALL_EXES}")
            list(APPEND _all_exes "${_exe_name}")
            set(VEXGRAPH_ALL_EXES "${_all_exes}" CACHE INTERNAL "All runnable executable targets")
        endif()
    endforeach()

    # Keep non-main fixture/test-helper files and test headers indexed for LSP/CLion.
    if(_fixture_srcs)
        add_library(${R_NAME}_fixtures OBJECT EXCLUDE_FROM_ALL ${_fixture_srcs} ${_test_hdrs})
        set_target_properties(${R_NAME}_fixtures PROPERTIES LINKER_LANGUAGE C)
        target_link_libraries(${R_NAME}_fixtures PRIVATE ${R_NAME} ${R_TEST_DEPS})
        vex_iquote(${R_NAME}_fixtures PRIVATE "${R_DIR}" ${R_EXTRA_INCLUDE_DIRS} ${R_TEST_INCLUDE_DIRS} "${VEXGRAPH_VEXC_ROOT}/debug")
    elseif(_test_hdrs AND _exe_srcs)
        list(GET _exe_srcs 0 _first_exe_src)
        vex_target_name_for_file("${_first_exe_src}" _first_exe_name)
        if(TARGET "${_first_exe_name}")
            target_sources(${_first_exe_name} PRIVATE ${_test_hdrs})
        endif()
    endif()
endfunction()

# ============================================================================
# LAYER 0: Floor, vex-c (lib/)
# ============================================================================
vex_add_repo(
    NAME vex_lib
    DIR "${VEXGRAPH_VEXC_ROOT}"
    EXTRA_INCLUDE_DIRS "${VEXGRAPH_VEXC_ROOT}/debug"
)

# ============================================================================
# LAYER 1: Runtime, re (vex/re/)
# ============================================================================
set(RE_FRAMEWORKS "")
if(APPLE)
    set(RE_FRAMEWORKS AppKit Foundation CoreFoundation CoreServices)
endif()
vex_add_repo(
    NAME vex_re
    DIR "${VEXGRAPH_ROOT}/vex/re"
    EXTRA_INCLUDE_DIRS "${VEXGRAPH_ROOT}/vex"
    DEPS vex_lib
    FRAMEWORKS ${RE_FRAMEWORKS}
)

# ============================================================================
# LAYER 2: Foundation, vexspoke (vex/vexspoke/)
# ============================================================================
set(VEXSPOKE_FRAMEWORKS "")
if(APPLE)
    set(VEXSPOKE_FRAMEWORKS
        Foundation CoreFoundation Security IOKit CoreGraphics
        ApplicationServices AppKit ImageIO SystemConfiguration
        CoreServices LocalAuthentication UniformTypeIdentifiers
        Network Metal)
endif()
vex_add_repo(
    NAME vex_vexspoke
    DIR "${VEXGRAPH_ROOT}/vex/vexspoke"
    EXTRA_INCLUDE_DIRS "${VEXGRAPH_ROOT}/vex"
    DEPS vex_re
    FRAMEWORKS ${VEXSPOKE_FRAMEWORKS}
)

# ============================================================================
# LAYER 3: Core Libraries
# ============================================================================
set(LIFETIME_FRAMEWORKS "")
if(APPLE)
    set(LIFETIME_FRAMEWORKS
        Cocoa AppKit Foundation CoreFoundation QuartzCore CoreVideo
        AVFoundation CoreMedia CoreGraphics CoreServices IOSurface
        CoreLocation Contacts EventKit Photos UserNotifications)
endif()
set(LIFETIME_DEPS vex_vexspoke)
if(CURSES_LIB)
    list(APPEND LIFETIME_DEPS "${CURSES_LIB}")
endif()
vex_add_repo(
    NAME vex_lifetime
    DIR "${VEXGRAPH_ROOT}/vex/lifetime"
    DEPS ${LIFETIME_DEPS}
    FRAMEWORKS ${LIFETIME_FRAMEWORKS}
)

set(SAMPLERATE_FRAMEWORKS "")
if(APPLE)
    set(SAMPLERATE_FRAMEWORKS
        AudioToolbox CoreAudio AVFoundation Foundation CoreFoundation)
endif()
vex_add_repo(
    NAME vex_samplerate
    DIR "${VEXGRAPH_ROOT}/vex/samplerate"
    DEPS vex_graphvex_api vex_vexspoke
    FRAMEWORKS ${SAMPLERATE_FRAMEWORKS}
)

vex_add_repo(
    NAME vex_parse
    DIR "${VEXGRAPH_ROOT}/vex/parse"
    DEPS vex_vexspoke
)

vex_add_repo(
    NAME vex_hotcwap
    DIR "${VEXGRAPH_ROOT}/vex/hotcwap"
    DEPS vex_lifetime vex_vexspoke
)

vex_add_repo(
    NAME vex_job
    DIR "${VEXGRAPH_ROOT}/vex/job"
    DEPS vex_vexspoke
)

vex_add_repo(
    NAME vex_sandcastles
    DIR "${VEXGRAPH_ROOT}/vex/sandcastles"
    DEPS vex_re
)

vex_add_repo(
    NAME vex_vexjs
    DIR "${VEXGRAPH_ROOT}/vex/vexjs"
    DEPS vex_re
)

vex_add_repo(
    NAME vex_harness
    DIR "${VEXGRAPH_ROOT}/vex/harness"
    DEPS vex_vexspoke
)

vex_add_repo(
    NAME vex_api_haven
    DIR "${VEXGRAPH_ROOT}/vex/api-haven"
    DEPS vex_vexspoke
)

vex_add_repo(
    NAME vex_sesh
    DIR "${VEXGRAPH_ROOT}/vex/sesh"
    DEPS vex_api_haven vex_vexspoke
    TEST_DEPS vex_graphvex_api
)

set(DETERMINANT_DEPS vex_vexspoke)
if(CURSES_LIB)
    list(APPEND DETERMINANT_DEPS "${CURSES_LIB}")
endif()
vex_add_repo(
    NAME vex_determinant
    DIR "${VEXGRAPH_ROOT}/vex/determinant"
    DEPS ${DETERMINANT_DEPS}
    TEST_DEPS vex_hotcwap
)

vex_add_repo(
    NAME vex_difference
    DIR "${VEXGRAPH_ROOT}/vex/difference"
    DEPS vex_determinant vex_hotcwap vex_vexspoke
)

# darkbase: engine/store/store.c still references shadowed Rust (rangoon) re_gmap_*.
set(DARKBASE_EXTRA_DEPS vex_vexspoke)
set(DARKBASE_SKIP_EXES "")
if(RANGOON_STATIC_LIB)
    list(APPEND DARKBASE_EXTRA_DEPS "${RANGOON_STATIC_LIB}")
else()
    set(DARKBASE_SKIP_EXES SKIP_LINK_EXECUTABLES)
endif()
vex_add_repo(
    NAME vex_darkbase
    DIR "${VEXGRAPH_ROOT}/vex/darkbase"
    EXTRA_INCLUDE_DIRS "${VEXGRAPH_ROOT}/vex/darkbase/engine" "${VEXGRAPH_RANGOON_ROOT}/include"
    DEPS ${DARKBASE_EXTRA_DEPS}
    ${DARKBASE_SKIP_EXES}
)

# ============================================================================
# LAYER 3b: Graphvex (new vio/Metal/compositor/meld + darling)
# ============================================================================
set(GRAPHVEX_API_FRAMEWORKS "")
if(APPLE)
    set(GRAPHVEX_API_FRAMEWORKS Metal AppKit Foundation CoreFoundation QuartzCore CoreGraphics ImageIO IOSurface)
endif()
vex_add_repo(
    NAME vex_graphvex_api
    DIR "${VEXGRAPH_ROOT}/vex/graphvex/api"
    EXTRA_INCLUDE_DIRS "${VEXGRAPH_ROOT}/vex/graphvex"
    DEPS vex_sandcastles vex_re
    FRAMEWORKS ${GRAPHVEX_API_FRAMEWORKS}
    MRC_FILES
        "${VEXGRAPH_ROOT}/vex/graphvex/api/metal/mtl_graphics.m"
        "${VEXGRAPH_ROOT}/vex/graphvex/api/metal/mtl_vpool.m"
        "${VEXGRAPH_ROOT}/vex/graphvex/api/metal/mtl_lane.m"
)

vex_add_repo(
    NAME vex_graphvex_compositor
    DIR "${VEXGRAPH_ROOT}/vex/graphvex/compositor"
    EXTRA_INCLUDE_DIRS "${VEXGRAPH_ROOT}/vex/graphvex"
    DEPS vex_graphvex_api vex_vexspoke
)

vex_add_repo(
    NAME vex_graphvex_meld
    DIR "${VEXGRAPH_ROOT}/vex/graphvex/meld"
    EXTRA_INCLUDE_DIRS "${VEXGRAPH_ROOT}/vex/graphvex"
    DEPS vex_graphvex_api vex_vexspoke
)

vex_add_repo(
    NAME vex_graphvex_ramon
    DIR "${VEXGRAPH_ROOT}/vex/graphvex/ramon"
    EXTRA_INCLUDE_DIRS "${VEXGRAPH_ROOT}/vex/graphvex"
    DEPS vex_graphvex_api vex_vexspoke vex_re
)

set(DATAMOSH_FRAMEWORKS "")
if(APPLE)
    set(DATAMOSH_FRAMEWORKS AVFoundation CoreMedia CoreVideo CoreGraphics IOSurface Foundation)
endif()
vex_add_repo(
    NAME vex_graphvex_datamosh
    DIR "${VEXGRAPH_ROOT}/vex/graphvex/datamosh"
    EXTRA_INCLUDE_DIRS "${VEXGRAPH_ROOT}/vex/graphvex"
    DEPS vex_graphvex_api vex_vexspoke vex_re
    FRAMEWORKS ${DATAMOSH_FRAMEWORKS}
)

set(GRAPHVEX_WINDOW_FRAMEWORKS "")
if(APPLE)
    set(GRAPHVEX_WINDOW_FRAMEWORKS AppKit Foundation QuartzCore CoreGraphics CoreVideo IOSurface IOKit)
endif()
vex_add_repo(
    NAME vex_graphvex_window
    DIR "${VEXGRAPH_ROOT}/vex/graphvex/window"
    EXTRA_INCLUDE_DIRS "${VEXGRAPH_ROOT}/vex/graphvex"
    DEPS vex_graphvex_api vex_lifetime vex_vexspoke
    TEST_DEPS vex_graphvex_compositor
    FRAMEWORKS ${GRAPHVEX_WINDOW_FRAMEWORKS}
)

# darling bridges graphvex/api, compositor (collage), meld, and lifetime.
# Legacy pre-rewrite api_old files (referencing ui/element.h, graphics/graphics.h,
# lang/image.h, vulkan/surface.h) are excluded until migrated or removed.
file(GLOB_RECURSE DARLING_PAGE_SOURCES CONFIGURE_DEPENDS "${VEXGRAPH_ROOT}/vex/graphvex/darling/test/pages/*.c")
vex_add_repo(
    NAME vex_graphvex_darling
    DIR "${VEXGRAPH_ROOT}/vex/graphvex/darling"
    EXTRA_INCLUDE_DIRS "${VEXGRAPH_ROOT}/vex/graphvex"
    EXCLUDE_REGEX
        "/c23/event_invoke\\.c$"
        "/color/color\\.c$"
        "/drawable/picture\\.c$"
        "/input/pointer\\.c$"
        "/properties/(add|remove|revalidate|set_corner_radius|set_cursor|set_location|set_maximum_size|set_minimum_size|set_size)\\.c$"
    TEST_INCLUDE_DIRS "${VEXGRAPH_ROOT}/vex/graphvex/darling/test"
    TEST_EXTRA_SOURCES
        "${VEXGRAPH_ROOT}/vex/graphvex/darling/test/app/demo_shell.c"
        "${VEXGRAPH_ROOT}/vex/graphvex/darling/test/edge_exhaust.c"
        ${DARLING_PAGE_SOURCES}
    DEPS vex_graphvex_api vex_graphvex_compositor vex_graphvex_meld vex_graphvex_ramon vex_graphvex_datamosh vex_graphvex_window vex_lifetime vex_vexspoke
)

vex_add_repo(
    NAME vex_graphvex_web
    DIR "${VEXGRAPH_ROOT}/vex/graphvex/web"
    DEPS vex_vexjs vex_re
)

# ============================================================================
# LAYER 4: Tools & Applications
# ============================================================================
vex_add_repo(
    NAME vex_b_lib
    DIR "${VEXGRAPH_ROOT}/vex/b"
    EXTRA_INCLUDE_DIRS "${VEXGRAPH_ROOT}/vex/b/b" "${VEXGRAPH_ROOT}/vex/b/adapters" "${VEXGRAPH_ROOT}/vex/b/adapters/lang"
    DEPS vex_vexspoke
)

vex_add_repo(
    NAME vex_func
    DIR "${VEXGRAPH_ROOT}/vex/func"
    DEPS vex_vexspoke
)

vex_add_repo(
    NAME vex_impedance
    DIR "${VEXGRAPH_ROOT}/vex/impedance"
    DEPS vex_samplerate vex_vexspoke
)

vex_add_repo(
    NAME vex_primeagen
    DIR "${VEXGRAPH_ROOT}/vex/primeagen"
    DEPS vex_determinant vex_hotcwap vex_api_haven vex_sesh vex_harness vex_parse vex_vexspoke
)

vex_add_repo(
    NAME vex_semicolon
    DIR "${VEXGRAPH_ROOT}/vex/semicolon"
    DEPS vex_graphvex_darling vex_determinant vex_parse vex_difference vex_vexspoke
)

vex_add_repo(
    NAME vex_main_app
    DIR "${VEXGRAPH_ROOT}/vex/_main"
    EXTRA_INCLUDE_DIRS "${VEXGRAPH_ROOT}/vex/_main/phase3" "${VEXGRAPH_ROOT}/vex/vexspoke/generic"
    DEPS vex_vexspoke
)

vex_add_repo(
    NAME vex_elrio
    DIR "${VEXGRAPH_ROOT}/vex/elrio"
    DEPS vex_sandcastles vex_vexjs vex_re
)

# vex-test: host executable (main.c) + reloadable app-main.c module (.dylib).
if(EXISTS "${VEXGRAPH_ROOT}/vex/vex-test/app-main.c" AND EXISTS "${VEXGRAPH_ROOT}/vex/vex-test/main.c")
    add_library(vex_test_app MODULE "${VEXGRAPH_ROOT}/vex/vex-test/app-main.c")
    set_target_properties(vex_test_app PROPERTIES LINKER_LANGUAGE C)
    target_link_libraries(vex_test_app PRIVATE vex_graphvex_darling vex_hotcwap vex_lifetime vex_vexspoke)
    vex_iquote(vex_test_app PRIVATE "${VEXGRAPH_ROOT}/vex/vex-test")

    add_executable(vex_test_host "${VEXGRAPH_ROOT}/vex/vex-test/main.c")
    set_target_properties(vex_test_host PROPERTIES LINKER_LANGUAGE C)
    target_link_libraries(vex_test_host PRIVATE vex_graphvex_darling vex_hotcwap vex_lifetime vex_vexspoke)
    vex_iquote(vex_test_host PRIVATE "${VEXGRAPH_ROOT}/vex/vex-test")
endif()

# ============================================================================
# Metal Shader Precompilation (.metal to .metallib)
# ============================================================================
if(APPLE)
    file(GLOB_RECURSE VEXGRAPH_METAL_SHADERS CONFIGURE_DEPENDS "${VEXGRAPH_ROOT}/vex/graphvex/*.metal")
    list(FILTER VEXGRAPH_METAL_SHADERS EXCLUDE REGEX "/(\\.b|\\.git|CMakeFiles|cmake-build[^/]*|target)/")

    execute_process(
        COMMAND xcrun -sdk macosx metal --version
        RESULT_VARIABLE _metal_probe_rc
        OUTPUT_QUIET
        ERROR_QUIET
    )
    set(VEXGRAPH_SHADER_OUT_DIR "${CMAKE_BINARY_DIR}/shaders")
    if(_metal_probe_rc EQUAL 0 AND VEXGRAPH_METAL_SHADERS)
        file(MAKE_DIRECTORY "${VEXGRAPH_SHADER_OUT_DIR}")
        set(_metallib_outputs "")
        foreach(_msl IN LISTS VEXGRAPH_METAL_SHADERS)
            get_filename_component(_stem "${_msl}" NAME_WE)
            set(_air "${VEXGRAPH_SHADER_OUT_DIR}/${_stem}.air")
            set(_lib "${VEXGRAPH_SHADER_OUT_DIR}/${_stem}.metallib")
            add_custom_command(
                OUTPUT "${_air}"
                COMMAND xcrun -sdk macosx metal -c -Wall -O2 "${_msl}" -o "${_air}"
                DEPENDS "${_msl}"
                COMMENT "Compiling Metal shader ${_stem}.metal"
                VERBATIM
            )
            add_custom_command(
                OUTPUT "${_lib}"
                COMMAND xcrun -sdk macosx metallib "${_air}" -o "${_lib}"
                DEPENDS "${_air}"
                COMMENT "Linking Metal library ${_stem}.metallib"
                VERBATIM
            )
            list(APPEND _metallib_outputs "${_lib}")
        endforeach()
        add_custom_target(vex_metal_shaders ALL
            DEPENDS ${_metallib_outputs}
            SOURCES ${VEXGRAPH_METAL_SHADERS}
        )
        add_dependencies(vex_graphvex_api vex_metal_shaders)
        add_dependencies(vex_graphvex_compositor vex_metal_shaders)
        add_dependencies(vex_graphvex_meld vex_metal_shaders)
        list(LENGTH _metallib_outputs _msl_count)
        message(STATUS "vexgraph Metal: precompiling ${_msl_count} shaders into ${VEXGRAPH_SHADER_OUT_DIR}/*.metallib")
    else()
        add_custom_target(vex_metal_shaders SOURCES ${VEXGRAPH_METAL_SHADERS})
        message(STATUS "vexgraph Metal: MetalToolchain unavailable; runtime .metal loading active (re-run cmake after xcodebuild -downloadComponent MetalToolchain)")
    endif()
endif()

# Summary
list(LENGTH VEXGRAPH_ALL_EXES _exe_count)
message(STATUS "vexgraph CMake: configured ${_exe_count} runnable executables + per-repo libraries (zero -I system shadowing)")
