#!/bin/bash
# tools/shell/build_semicolon_app.sh -- repeatable Semicolon.app build,
# Objective-C/C support object rebuild, and .metal shader sync.
#
# Usage:
#   ./tools/shell/build_semicolon_app.sh [--rebuild]
set -euo pipefail

here=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
root=$(CDPATH= cd -- "$here/../.." && pwd)
cd "$root"

rebuild=0
for arg in "$@"; do
    case "$arg" in
        --rebuild) rebuild=1 ;;
        *)
            echo "build_semicolon_app.sh: unknown option '$arg'" >&2
            exit 1
            ;;
    esac
done

obj_dir="$root/.b/semicolon_app_obj"
mkdir -p "$obj_dir"

includes=(
    -iquote "$root/lib"
    -iquote "$root/lib/lang"
    -iquote "$root/lib/debug"
    -iquote "$root/vex/semicolon"
    -iquote "$root/vex/parse"
    -iquote "$root/vex/determinant"
    -iquote "$root/vex/difference"
    -iquote "$root/vex/graphvex/darling"
    -iquote "$root/vex/graphvex/compositor"
    -iquote "$root/vex/graphvex/datamosh"
    -iquote "$root/vex/graphvex/meld"
    -iquote "$root/vex/graphvex/ramon"
    -iquote "$root/vex/graphvex/window"
    -iquote "$root/vex/graphvex/api"
    -iquote "$root/vex/graphvex"
    -iquote "$root/vex/lifetime"
    -iquote "$root/vex/vexspoke"
    -iquote "$root/vex/sandcastles"
    -iquote "$root/vex/re"
    -iquote "$root/vex"
)

compile_obj() {
    src=$1
    obj=$2
    dep=${3:-}
    need=0
    if [ "$rebuild" -eq 1 ] || [ ! -f "$obj" ] || [ "$src" -nt "$obj" ]; then
        need=1
    elif [ -n "$dep" ] && [ "$dep" -nt "$obj" ]; then
        need=1
    fi
    if [ "$need" -eq 1 ]; then
        echo "  CC $src"
        extra_flags=()
        case "$src" in
            *.m) extra_flags=(-Wno-arc-bridge-casts-disallowed-in-nonarc) ;;
        esac
        clang -std=gnu23 -g -O2 -Wall -Wextra -Werror \
            ${extra_flags[@]+"${extra_flags[@]}"} "${includes[@]}" -c "$src" -o "$obj"
    fi
}

compile_obj "$root/vex/graphvex/api/metal/mtl_graphics.m" "$obj_dir/mtl_graphics.o" "$root/vex/graphvex/api/metal/mtl_internal.h"
compile_obj "$root/vex/graphvex/api/metal/mtl_vpool.m" "$obj_dir/mtl_vpool.o" "$root/vex/graphvex/api/metal/mtl_internal.h"
compile_obj "$root/vex/graphvex/api/metal/mtl_lane.m" "$obj_dir/mtl_lane.o" "$root/vex/graphvex/api/metal/mtl_lane.h"
compile_obj "$root/vex/sandcastles/nio/secure_mem.c" "$obj_dir/secure_mem.o" "$root/vex/sandcastles/nio/nio.h"
compile_obj "$root/vex/graphvex/compositor/source/source_cocoa.m" "$obj_dir/source_cocoa.o" "$root/vex/graphvex/compositor/source/source.h"
compile_obj "$root/vex/graphvex/compositor/text/text_cocoa.m" "$obj_dir/text_cocoa.o" "$root/vex/graphvex/compositor/text/text.h"
compile_obj "$root/vex/graphvex/window/macos/macos_event.m" "$obj_dir/macos_event.o" "$root/vex/graphvex/window/macos/macos_window_internal.h"
compile_obj "$root/vex/graphvex/window/macos/macos_effect.m" "$obj_dir/macos_effect.o" "$root/vex/graphvex/window/macos/macos_window_internal.h"
compile_obj "$root/vex/graphvex/window/macos/macos_traffic_light.m" "$obj_dir/macos_traffic_light.o" "$root/vex/graphvex/window/macos/macos_window_internal.h"
compile_obj "$root/vex/graphvex/window/macos/macos_window_cocoa.m" "$obj_dir/macos_window_cocoa.o" "$root/vex/graphvex/window/macos/macos_window_internal.h"
compile_obj "$root/vex/graphvex/api/image/io/image_io_cocoa.m" "$obj_dir/image_io_cocoa.o" "$root/vex/graphvex/api/image/io/image_io.h"
compile_obj "$root/vex/graphvex/datamosh/avf/avf_decoder_cocoa.m" "$obj_dir/avf_decoder_cocoa.o" "$root/vex/graphvex/datamosh/avf/avf_decoder.h"
compile_obj "$root/vex/graphvex/datamosh/avf/avf_convert_cocoa.m" "$obj_dir/avf_convert_cocoa.o" "$root/vex/graphvex/datamosh/avf/avf_convert.h"
compile_obj "$root/vex/lifetime/window/window_cocoa.m" "$obj_dir/window_cocoa.o" "$root/vex/lifetime/window/window.h"
compile_obj "$root/vex/lifetime/dialog/menu_bar_cocoa.m" "$obj_dir/menu_bar_cocoa.o" "$root/vex/lifetime/dialog/menu_bar.h"
compile_obj "$root/vex/lifetime/dialog/status_bar_cocoa.m" "$obj_dir/status_bar_cocoa.o" "$root/vex/lifetime/dialog/status_bar.h"
compile_obj "$root/vex/lifetime/dialog/file_dialog_cocoa.m" "$obj_dir/file_dialog_cocoa.o" "$root/vex/lifetime/dialog/file_dialog.h"
compile_obj "$root/vex/re/clipboard/clipboard_mac.m" "$obj_dir/clipboard_mac.o" "$root/vex/re/clipboard/clipboard.h"
compile_obj "$root/vex/re/io/dialog/re_file_dialog_cocoa.m" "$obj_dir/re_file_dialog_cocoa.o" "$root/vex/re/io/dialog/re_file_dialog.h"

c_srcs=()
while IFS= read -r f; do
    c_srcs+=("$f")
done < <(
    find \
        "$root/lib" \
        "$root/vex/re" \
        "$root/vex/vexspoke/time" \
        "$root/vex/vexspoke/nio" \
        "$root/vex/vexspoke/math" \
        "$root/vex/vexspoke/lang" \
        "$root/vex/vexspoke/input" \
        "$root/vex/vexspoke/regex" \
        "$root/vex/lifetime/window" \
        "$root/vex/lifetime/capability" \
        "$root/vex/lifetime/nio" \
        "$root/vex/graphvex/api" \
        "$root/vex/graphvex/compositor" \
        "$root/vex/graphvex/datamosh" \
        "$root/vex/graphvex/meld" \
        "$root/vex/graphvex/ramon" \
        "$root/vex/graphvex/window" \
        "$root/vex/graphvex/darling" \
        "$root/vex/parse" \
        "$root/vex/semicolon" \
        -name '*.c' \
        -not -name 'hello.c' \
        -not -path '*/test/*' \
        -not -path '*/tests/*' \
        -not -path '*/corpus/*' \
        -not -path '*/substrate/*' \
        -not -path '*/benchmarks/*' \
        -not -path '*/examples/*' \
        -not -path '*/darling/c23/event_invoke.c' \
        -not -path '*/darling/color/color.c' \
        -not -path '*/darling/drawable/picture.c' \
        -not -path '*/darling/input/pointer.c' \
        -not -path '*/darling/properties/*' \
        | sort
)

c_srcs+=(
    "$root/vex/determinant/nio/determinant_memory.c"
    "$root/vex/determinant/ui/surface/terminal_canvas.c"
    "$root/vex/determinant/ui/surface/terminal_surface.c"
    "$root/vex/determinant/events/terminal_input.c"
)

out_tmp="$obj_dir/Semicolon.new"
app_bin="$root/Semicolon.app/Contents/MacOS/Semicolon"
shader_dst="$root/Semicolon.app/Contents/Resources/shader/msl"
mkdir -p "$(dirname "$app_bin")" "$shader_dst"

echo "  LD Semicolon"
clang -std=gnu23 -g -O2 -Wall -Wextra \
    "${includes[@]}" \
    "${c_srcs[@]}" \
    "$obj_dir/mtl_graphics.o" \
    "$obj_dir/mtl_vpool.o" \
    "$obj_dir/mtl_lane.o" \
    "$obj_dir/secure_mem.o" \
    "$obj_dir/source_cocoa.o" \
    "$obj_dir/text_cocoa.o" \
    "$obj_dir/macos_event.o" \
    "$obj_dir/macos_effect.o" \
    "$obj_dir/macos_traffic_light.o" \
    "$obj_dir/macos_window_cocoa.o" \
    "$obj_dir/image_io_cocoa.o" \
    "$obj_dir/avf_decoder_cocoa.o" \
    "$obj_dir/avf_convert_cocoa.o" \
    "$obj_dir/window_cocoa.o" \
    "$obj_dir/menu_bar_cocoa.o" \
    "$obj_dir/status_bar_cocoa.o" \
    "$obj_dir/file_dialog_cocoa.o" \
    "$obj_dir/clipboard_mac.o" \
    "$obj_dir/re_file_dialog_cocoa.o" \
    -framework Foundation -framework Metal -framework QuartzCore -framework AppKit \
    -framework CoreGraphics -framework CoreText -framework CoreVideo -framework IOKit \
    -framework AVFoundation -framework CoreMedia \
    -framework IOSurface -framework ImageIO -framework CoreFoundation -framework CoreServices \
    -lm -lpthread \
    -o "$out_tmp"

mv -f "$out_tmp" "$app_bin"
cp -f "$root/vex/graphvex/compositor/shader/msl/"*.metal "$shader_dst/"
echo "Built $root/Semicolon.app"
