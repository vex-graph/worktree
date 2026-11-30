#!/usr/bin/env python3
"""
edge_matrix.py -- (2 + e)^k combinatorial edge-case & exhaustion generator,
generic C23 vector emitter, per-repo strict C23 + ASan+UBSan runner, and
headless driver for the vexgraph ecosystem.
"""

from __future__ import annotations

import argparse
import glob
import itertools
import json
import os
import random
import re
import subprocess
import sys
from typing import Any, Dict, List, Tuple


PRESETS: Dict[str, Dict[str, List[str]]] = {
    "transforms": {
        "location_anchor": ["off", "on", "neg_offset", "nan_offset"],
        "scale_xy": ["off", "on", "zero", "negative_mirror", "nan", "inf"],
        "ui_scale": ["off", "on", "tiny_0.05", "huge_16", "zero", "neg", "nan"],
        "rot_z": ["off", "on", "360_wrap", "neg_720", "nan"],
        "rot_xy_persp": ["off", "on", "90deg_edge", "zero_persp", "nan"],
        "nested_clip": ["off", "on", "zero_size_clip", "deep_5"],
    },
    "darling-layering": {
        "element_kind": ["off_panel", "on_leaf_button", "scroll_container", "input_widget", "overlay_widget", "media_canvas"],
        "layer_band": ["off_middle", "on_top4", "bottom4", "reject_top_maximum_5", "reject_underflow_neg5", "reject_int_max", "reject_int_min"],
        "z_value": ["off_0", "on_pos_10", "neg_10", "collision_pushdown", "int_min_underflow", "int_max_ceiling"],
        "sibling_order": ["off_single", "on_chain_6_to_10", "cross_layer_iso", "over_128_children"],
        "overlay_privilege": ["off_none", "on_combobox", "menu_context", "popover_tooltip", "palette_sheet_toast"],
        "pointer_hit": ["off_none", "on_top_layer_wins", "same_layer_high_z_wins", "overlay_beats_top4"],
    },
    "slider-progress": {
        "orientation": ["off_horiz", "on_vert"],
        "value": ["off_0", "on_mid", "one", "neg", "over_1", "nan", "inf"],
        "range_min_max": ["off_0_100", "on_neg_pos", "inverted_min_gt_max", "equal_min_max", "nan"],
        "step": ["off_0", "on_5", "neg", "nan"],
        "handle": ["off_hidden", "on_square", "circle_radius", "custom_panel", "nullptr_swap"],
    },
    "lists-tables": {
        "items_rows": ["off_0", "on_many", "one", "cap_boundary"],
        "spacing": ["off_0", "on_pos", "neg", "nan"],
        "selection": ["off_none", "on_valid", "neg_1", "oob_index"],
        "sort_collapse": ["off", "on_asc", "on_desc", "invalid_id"],
    },
    "svg-markdown": {
        "input": ["off_empty", "on_rich", "nullptr", "malformed", "huge"],
        "gradients": ["off_solid", "on_linear", "radial", "conic", "0_stops", "4_stops"],
        "path_numbers": ["off", "on", "zero_arc", "nan_coord"],
    },
    "dialogs-menus": {
        "mode": ["off_in_frame", "on_window", "headless_fallback"],
        "modality": ["off_modeless", "on_modal", "double_open", "double_close"],
        "menu_items": ["off_0", "on_nested", "null_title", "invalid_id"],
    },
    "memory-cve": {
        "alloc_kind": ["off_slab", "on_span", "budget_oom", "zero_bytes"],
        "free_op": ["off_live", "on_single_free", "double_free", "freed_sentinel", "interior_ptr", "wrong_arena", "tampered_header"],
        "fault_policy": ["off_abort_death_test", "on_return_false_race_scope"],
        "uaf_probe": ["off_none", "on_safe_header", "realloc_after_free", "transient_stale"],
        "concurrency": ["off_single_thread", "on_8thread_df_race", "4thread_contention"],
    },
    "text-variables": {
        "string_val": ["off_empty", "on_ascii", "nullptr", "invalid_utf8", "huge_64k"],
        "variable_len": ["off_0", "on_23_exact", "24_overflow", "64_trunc"],
        "varchar_limit": ["off_0", "on_exact", "limit_plus_1", "mid_utf8"],
    },
    "text-inputs": {
        "mode": ["off_single", "on_multiline", "masked_password"],
        "text_val": ["off_empty", "on_hello", "nullptr", "max_len_clip"],
        "edit_op": ["off_none", "on_type_backspace", "paste_undo", "select_all"],
        "state": ["off_normal", "on_readonly", "error_state", "disabled"],
    },
    "toggles-pickers": {
        "toggle_state": ["off_false", "on_true", "indeterminate"],
        "range_vals": ["off_valid", "on_swapped_min_max", "equal_bounds", "nan_inf"],
        "picker_val": ["off_default", "on_custom_rgba", "oob_month_day", "feb_29_leap"],
    },
    "overlays-feedback": {
        "overlay_kind": ["off_tooltip", "on_popover", "sheet_modal", "command_palette", "toast_stack"],
        "lifecycle": ["off_closed", "on_open_close", "double_open", "esc_outside_dismiss"],
        "query_tick": ["off_0", "on_filter_match", "auto_dismiss_timeout", "nan_dt"],
    },
    "media-scene-gif": {
        "source": ["off_procedural_gif", "on_synthetic_video", "avf_missing_file", "meld_3d_ring"],
        "playback": ["off_paused", "on_playing", "seek_end", "nan_rate"],
        "orbit_zoom": ["off_default", "on_drag_orbit", "wireframe_toggle", "singular_dist"],
    },
    "markdown-flavors": {
        "flavor": ["off_default", "on_github_strict", "discord_spoilers"],
        "table_shape": ["off_none", "on_valid_gfm", "bad_col_count", "no_divider"],
        "inline_syntax": ["off_plain", "on_spoilers_tasks", "nested_delims", "empty_nullptr"],
    },
    "re": {
        "alloc_kind": ["off_slab_small", "on_span_large", "zero_bytes", "oversize_overflow", "budget_oom"],
        "free_op": ["off_live", "on_single_free", "double_free", "freed_sentinel", "interior_ptr", "wrong_arena"],
        "reactive_op": ["off_none", "on_rset_hook", "same_val_noop", "unhook_then_set", "tombstone_free"],
        "string_val": ["off_empty", "on_ascii", "nullptr", "invalid_utf8", "huge_4k"],
        "varchar_limit": ["off_0", "on_exact", "limit_plus_1", "format_convert"],
        "io_mode": ["off_none", "on_read_write", "null_path", "neg_seek", "missing_file"],
    },
    "vexspoke": {
        "ring_mode": ["off_empty", "on_fifo_wrap", "cap_zero", "full_overflow", "mpmc_contention"],
        "key_state": ["off_idle", "on_press_release", "oob_keycode", "repeat_flood"],
        "mouse_state": ["off_idle", "on_move_click", "nan_coords", "inf_wheel", "oob_button"],
        "touch_state": ["off_none", "on_multi_touch", "max_touches_plus_1", "neg_id"],
        "time_scale": ["off_normal", "on_fast", "zero_dt", "neg_dt", "nan_dt"],
        "vthread_op": ["off_single", "on_spawn_join", "zero_timeout", "null_fn"],
    },
    "lifetime": {
        "window_mode": ["off_headless", "on_configured", "zero_size", "neg_size"],
        "geometry": ["off_origin", "on_offset", "huge_coords", "nan_bounds"],
        "scale_factor": ["off_1x", "on_2x_retina", "zero_scale", "neg_scale", "nan_scale"],
        "focus_state": ["off_unfocused", "on_focused", "toggle_rapid", "minimized"],
        "lifecycle": ["off_init", "on_active", "double_close", "post_close_query"],
    },
    "hotcwap": {
        "ledger_mode": ["off_empty", "on_populated", "null_path", "corrupt_entry", "cap_boundary"],
        "module_state": ["off_unloaded", "on_loaded", "missing_path", "bad_symbol"],
        "swap_op": ["off_none", "on_hot_swap", "double_swap", "null_target"],
        "reload_trigger": ["off_idle", "on_mtime_bump", "rapid_burst", "same_hash_noop"],
        "rollback": ["off_none", "on_fail_rollback", "nested_fail", "clean_recover"],
    },
    "vexjs": {
        "lexer_input": ["off_empty", "on_valid_expr", "nullptr", "unterminated_str", "invalid_utf8"],
        "parser_form": ["off_literal", "on_let_arith", "unbalanced_paren", "deep_nesting", "syntax_error"],
        "vm_exec": ["off_noop", "on_console_log", "div_by_zero", "undefined_var", "huge_output"],
        "gc_cycle": ["off_no_gc", "on_cyclic_collect", "root_pin_unpin", "empty_heap_gc"],
        "value_edge": ["off_int32", "on_double", "nan_val", "inf_val", "neg_zero"],
    },
    "sandcastles": {
        "policy_profile": ["off_zero_invalid", "on_web_content", "request_server", "image_decoder", "custom_tmp"],
        "ipc_payload": ["off_empty", "on_framed_msg", "oversize_msg", "zero_timeout", "closed_fd"],
        "secure_mem": ["off_alloc_free", "on_quarantine", "stale_handle_uaf", "double_free_handle", "oom_budget"],
        "file_access": ["off_denied_etc", "on_brokered_fd", "path_traversal", "null_path", "write_denied"],
        "isolation": ["off_in_proc", "on_probe_compute", "denied_socket", "denied_fs"],
    },
    "darkbase": {
        "page_op": ["off_empty", "on_read_write", "oob_page_id", "corrupt_magic", "zero_buf"],
        "wal_mode": ["off_none", "on_append_sync", "truncated_record", "bad_crc"],
        "store_key": ["off_empty", "on_ascii_key", "nullptr", "oversize_key", "missing_key"],
        "protocol_msg": ["off_empty", "on_valid_frame", "truncated_hdr", "bad_opcode", "huge_len"],
        "txn_state": ["off_idle", "on_commit", "abort_rollback", "double_commit"],
    },
    "determinant": {
        "term_size": ["off_80x24", "on_120x40", "zero_size", "huge_size"],
        "event_kind": ["off_none", "on_key_input", "mouse_oob", "resize_zero", "invalid_seq"],
        "format_input": ["off_empty", "on_styled_text", "nullptr", "invalid_utf8", "trunc_buf"],
        "ui_layout": ["off_single", "on_split_pane", "min_gt_max", "zero_rect"],
        "cli_args": ["off_empty", "on_flags", "null_argv", "unknown_flag"],
    },
    "ramon": {
        "math_vec": ["off_zero", "on_unit", "nan_vec", "inf_vec", "neg_zero"],
        "bound_box": ["off_unit", "on_offset", "inverted_min_max", "zero_extents", "nan_bounds"],
        "anim_time": ["off_0", "on_mid", "over_duration", "neg_dt", "nan_dt"],
        "keyframe": ["off_0_keys", "on_multi_keys", "duplicate_t", "unsorted_t"],
        "physics_step": ["off_rest", "on_gravity", "zero_mass", "huge_dt", "nan_vel"],
    },
    "graphvex-api": {
        "arena_kind": ["off_main", "on_geom", "buffer_arena", "shader_arena", "secure_arena"],
        "image_dims": ["off_64x64", "on_256x128", "zero_dims", "oversize_dims"],
        "buffer_op": ["off_empty", "on_upload", "null_data", "zero_bytes", "oob_offset"],
        "rect_bounds": ["off_valid", "on_offset", "neg_size", "nan_rect", "inf_rect"],
        "color_val": ["off_black", "on_rgba", "nan_channel", "over_one"],
    },
    "compositor": {
        "element_geom": ["off_valid", "on_transformed", "zero_size", "nan_pos", "inf_scale"],
        "damage_rect": ["off_empty", "on_dirty_merge", "neg_rect", "nan_rect", "overflow_union"],
        "group_tree": ["off_flat", "on_nested", "self_parent_cycle", "null_child"],
        "schedule_dt": ["off_16ms", "on_60hz", "zero_dt", "neg_dt", "nan_dt"],
        "text_run": ["off_empty", "on_ascii", "nullptr", "invalid_utf8", "zero_font_size"],
    },
    "datamosh": {
        "stream_mode": ["off_synthetic", "on_valid_frames", "missing_path", "null_path", "corrupt_hdr"],
        "frame_dims": ["off_64x36", "on_320x180", "zero_dims", "odd_dims", "oversize_dims"],
        "pixel_fmt": ["off_rgba8", "on_bgra8", "yuv420", "invalid_fmt"],
        "seek_pos": ["off_0", "on_mid", "past_end", "neg_ts", "u64_max"],
        "pool_budget": ["off_default", "on_reuse", "exhaust_oom", "double_release"],
    },
}


REPO_CONFIGS: Dict[str, Dict[str, Any]] = {
    "re": {
        "preset": "re",
        "repo_dir": "vex/re",
        "deps": [],
        "objc": False,
        "frameworks": ["CoreFoundation", "CoreServices"],
        "exclude_patterns": ["/cli/", "/example/", "/examples/", "/benchmarks/", "/io/dialog/", "/clipboard/"],
    },
    "vexspoke": {
        "preset": "vexspoke",
        "repo_dir": "vex/vexspoke",
        "deps": ["vex/re"],
        "objc": True,
        "frameworks": ["CoreFoundation", "CoreServices", "Security", "AppKit", "Foundation", "CoreGraphics", "IOKit", "Metal"],
        "exclude_patterns": ["/example/", "/examples/", "/benchmarks/", "/net/tls_apple.m", "/security/touchid_cocoa.m", "/system/image_mac.m"],
    },
    "lifetime": {
        "preset": "lifetime",
        "repo_dir": "vex/lifetime",
        "deps": ["vex/re", "vex/vexspoke"],
        "objc": True,
        "frameworks": ["CoreFoundation", "CoreServices", "Security", "AppKit", "Foundation", "QuartzCore", "CoreGraphics", "IOKit", "IOSurface", "Metal", "AVFoundation", "CoreLocation", "Contacts", "EventKit", "Photos", "UserNotifications"],
        "libs": ["-lncurses"],
        "exclude_patterns": ["/example/", "/examples/", "/benchmarks/", "/window/file_dialog_cocoa.m"],
    },
    "hotcwap": {
        "preset": "hotcwap",
        "repo_dir": "vex/hotcwap",
        "deps": ["vex/re", "vex/vexspoke", "vex/lifetime"],
        "objc": False,
        "frameworks": ["CoreFoundation", "CoreServices", "Security", "AppKit", "Foundation", "QuartzCore", "CoreGraphics", "IOKit", "IOSurface", "Metal", "AVFoundation", "CoreLocation", "Contacts", "EventKit", "Photos", "UserNotifications"],
        "libs": ["-lncurses"],
        "exclude_patterns": ["/example/", "/examples/", "/benchmarks/"],
    },
    "vexjs": {
        "preset": "vexjs",
        "repo_dir": "vex/vexjs",
        "deps": ["vex/re"],
        "objc": False,
        "frameworks": ["CoreFoundation", "CoreServices"],
        "exclude_patterns": ["/example/", "/examples/", "/benchmarks/"],
    },
    "sandcastles": {
        "preset": "sandcastles",
        "repo_dir": "vex/sandcastles",
        "deps": ["vex/re"],
        "objc": False,
        "frameworks": ["CoreFoundation", "CoreServices"],
        "exclude_patterns": ["/example/", "/examples/", "/benchmarks/"],
    },
    "darkbase": {
        "preset": "darkbase",
        "repo_dir": "vex/darkbase",
        "deps": ["vex/re", "vex/vexspoke"],
        "extra_includes": ["engine", "headless"],
        "objc": False,
        "frameworks": ["CoreFoundation", "CoreServices", "Security", "AppKit", "Foundation", "CoreGraphics", "IOKit", "Metal"],
        "exclude_patterns": ["/cli/", "/example/", "/examples/", "/benchmarks/", "/engine/store/", "/engine/database/", "/service/"],
    },
    "determinant": {
        "preset": "determinant",
        "repo_dir": "vex/determinant",
        "deps": ["vex/re", "vex/vexspoke"],
        "objc": False,
        "frameworks": ["CoreFoundation", "CoreServices", "Security", "AppKit", "Foundation", "CoreGraphics", "IOKit", "Metal"],
        "exclude_patterns": ["/example/", "/examples/", "/benchmarks/"],
    },
    "graphvex/ramon": {
        "preset": "ramon",
        "repo_dir": "vex/graphvex/ramon",
        "deps": ["vex/re", "vex/sandcastles", "vex/graphvex/api"],
        "objc": False,
        "frameworks": ["CoreFoundation", "CoreServices", "AppKit", "Foundation", "Metal", "QuartzCore", "CoreGraphics", "ImageIO", "IOSurface"],
        "exclude_patterns": ["/example/", "/examples/", "/benchmarks/"],
    },
    "graphvex/api": {
        "preset": "graphvex-api",
        "repo_dir": "vex/graphvex/api",
        "deps": ["vex/re", "vex/sandcastles"],
        "objc": True,
        "frameworks": ["CoreFoundation", "CoreServices", "AppKit", "Foundation", "Metal", "QuartzCore", "CoreGraphics", "ImageIO", "IOSurface"],
        "exclude_patterns": ["/example/", "/examples/", "/benchmarks/"],
    },
    "graphvex/compositor": {
        "preset": "compositor",
        "repo_dir": "vex/graphvex/compositor",
        "deps": ["vex/re", "vex/sandcastles", "vex/graphvex/api"],
        "objc": True,
        "frameworks": ["CoreFoundation", "CoreServices", "Foundation", "AppKit", "Metal", "QuartzCore", "CoreGraphics", "CoreText", "ImageIO", "IOSurface"],
        "exclude_patterns": ["/example/", "/examples/", "/benchmarks/"],
    },
    "graphvex/datamosh": {
        "preset": "datamosh",
        "repo_dir": "vex/graphvex/datamosh",
        "deps": ["vex/re", "vex/sandcastles", "vex/graphvex/api"],
        "objc": True,
        "frameworks": ["CoreFoundation", "CoreServices", "AppKit", "Foundation", "Metal", "QuartzCore", "CoreGraphics", "ImageIO", "IOSurface", "AVFoundation", "CoreMedia", "CoreVideo"],
        "exclude_patterns": ["/example/", "/examples/", "/benchmarks/"],
    },
}


def space_size(axes: Dict[str, List[str]]) -> int:
    prod = 1
    for states in axes.values():
        prod *= len(states)
    return prod


def generate_2k(axes: Dict[str, List[str]]) -> List[Dict[str, str]]:
    names = list(axes.keys())
    out = []
    for bits in itertools.product([0, 1], repeat=len(names)):
        vec = {}
        for name, bit in zip(names, bits):
            states = axes[name]
            vec[name] = states[1] if (bit == 1 and len(states) > 1) else states[0]
        out.append(vec)
    return out


def generate_pairwise(axes: Dict[str, List[str]], seed: int = 42) -> List[Dict[str, str]]:
    rng = random.Random(seed)
    names = list(axes.keys())
    k = len(names)
    if k < 2:
        return [{names[0]: s} for s in axes[names[0]]] if k == 1 else []

    uncovered: set[Tuple[int, str, int, str]] = set()
    for i in range(k):
        for j in range(i + 1, k):
            for si in axes[names[i]]:
                for sj in axes[names[j]]:
                    uncovered.add((i, si, j, sj))

    rows: List[Dict[str, str]] = []
    while uncovered:
        best_vec: List[str] = []
        best_gain = -1
        for _ in range(32):
            cand = [rng.choice(axes[names[idx]]) for idx in range(k)]
            gain = 0
            for i in range(k):
                for j in range(i + 1, k):
                    if (i, cand[i], j, cand[j]) in uncovered:
                        gain += 1
            if gain > best_gain:
                best_gain = gain
                best_vec = cand
        if best_gain <= 0:
            pair = next(iter(uncovered))
            best_vec = [rng.choice(axes[names[idx]]) for idx in range(k)]
            best_vec[pair[0]] = pair[1]
            best_vec[pair[2]] = pair[3]

        for i in range(k):
            for j in range(i + 1, k):
                uncovered.discard((i, best_vec[i], j, best_vec[j]))
        rows.append({names[idx]: best_vec[idx] for idx in range(k)})
    return rows


def verify_pairwise_coverage(axes: Dict[str, List[str]], rows: List[Dict[str, str]]) -> bool:
    names = list(axes.keys())
    k = len(names)
    seen = set()
    for row in rows:
        for i in range(k):
            for j in range(i + 1, k):
                seen.add((i, row[names[i]], j, row[names[j]]))
    expected = 0
    for i in range(k):
        for j in range(i + 1, k):
            expected += len(axes[names[i]]) * len(axes[names[j]])
    return len(seen) == expected


def generate_chaos(axes: Dict[str, List[str]], seed: int, samples: int) -> List[Dict[str, str]]:
    rng = random.Random(seed)
    names = list(axes.keys())
    return [{n: rng.choice(axes[n]) for n in names} for _ in range(samples)]


def to_camel_field(axis_name: str) -> str:
    parts = [p for p in re.split(r"[^a-zA-Z0-9]+", axis_name) if p]
    if not parts:
        return "axisMode"
    head = parts[0].lower()
    tail = "".join(p[0].upper() + p[1:] for p in parts[1:])
    return head + tail + "Mode"


def to_upper_ident(name: str) -> str:
    cleaned = re.sub(r"[^a-zA-Z0-9]+", "_", name).strip("_").upper()
    return cleaned if cleaned else "EDGE"


def to_pascal_ident(name: str) -> str:
    parts = [p for p in re.split(r"[^a-zA-Z0-9]+", name) if p]
    return "".join(p[0].upper() + p[1:] for p in parts) if parts else "Edge"


def emit_c_header(
    path: str,
    preset_name: str,
    axes: Dict[str, List[str]],
    rows: List[Dict[str, str]],
    guard: str | None = None,
    struct_name: str | None = None,
    symbol: str | None = None,
    count_macro: str | None = None,
) -> None:
    names = list(axes.keys())
    upper = to_upper_ident(preset_name)
    pascal = to_pascal_ident(preset_name)

    if preset_name == "transforms" and not guard and not struct_name and not symbol:
        guard = "DARLING_TEST_EDGE_MATRIX_VECTORS_H"
        struct_name = "EdgeTransformVector"
        symbol = "g_edgeTransformPairwise"
        count_macro = count_macro or "EDGE_TRANSFORM_PAIRWISE_COUNT"
        fields = [
            "locationMode",
            "scaleMode",
            "uiScaleMode",
            "rotZMode",
            "rotXYMode",
            "clipMode",
        ]
    else:
        guard = guard or f"VEX_{upper}_TEST_EDGE_MATRIX_VECTORS_H"
        struct_name = struct_name or f"Edge{pascal}Vector"
        symbol = symbol or f"g_edge{pascal}Pairwise"
        count_macro = count_macro or f"EDGE_{upper}_PAIRWISE_COUNT"
        fields = [to_camel_field(n) for n in names]

    doc_lines = [
        "/**",
        f" * Generated t=2 pairwise covering array for preset '{preset_name}'.",
        f" * Full (2+e)^k space: {space_size(axes)} | 2^k core: {1 << len(names)} | pairwise vectors: {len(rows)}.",
        " *",
    ]
    max_field_len = max((len(f) for f in fields), default=4)
    for field, axis_name in zip(fields, names):
        states = axes[axis_name]
        state_desc = ", ".join(f"{idx}={st}" for idx, st in enumerate(states))
        doc_lines.append(f" * u8 {field:<{max_field_len}} - {state_desc}")
    doc_lines.append(" */")

    lines = [
        f"#ifndef {guard}",
        f"#define {guard}",
        "",
        "#include \"vex.h\"",
        "",
        f"#define {count_macro} {len(rows)}u",
        "",
        *doc_lines,
        f"typedef struct {struct_name} {{",
    ]
    for field in fields:
        lines.append(f"    u8 {field};")
    lines.extend([
        f"}} {struct_name};",
        "",
        "/**",
        f" * Covering array of {len(rows)} t=2 pairwise vectors for preset '{preset_name}'.",
        " */",
        f"static const {struct_name} {symbol}[{count_macro}] = {{",
    ])
    for idx, row in enumerate(rows):
        vals = [str(axes[n].index(row[n])) for n in names]
        comma = "," if idx + 1 < len(rows) else ""
        lines.append(f"    {{ {', '.join(vals)} }}{comma}")
    lines.extend(["};", "", "#endif", ""])
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines))


def _worktree_root() -> str:
    return os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))


def _collect_dir_sources(
    base_dir: str,
    include_objc: bool = False,
    exclude_patterns: List[str] | None = None,
) -> List[str]:
    patterns = ["*.c"]
    if include_objc and sys.platform == "darwin":
        patterns.append("*.m")
    out: List[str] = []
    excludes = exclude_patterns or []
    for pat in patterns:
        for p in sorted(glob.glob(os.path.join(base_dir, "**", pat), recursive=True)):
            norm = p.replace("\\", "/")
            if "/test/" in norm or "/tests/" in norm or "/.git/" in norm or "/build/" in norm or "/.b/" in norm:
                continue
            if any(ex in norm for ex in excludes):
                continue
            out.append(p)
    return out


def _repo_slug(repo_name: str) -> str:
    return re.sub(r"[^a-zA-Z0-9]+", "_", repo_name).strip("_")


def run_repo_exhaust(repo_name: str, seeds: List[int]) -> int:
    if repo_name not in REPO_CONFIGS:
        print(f"edge_matrix: unknown repo '{repo_name}'. Known: {', '.join(REPO_CONFIGS.keys())}", file=sys.stderr)
        return 1

    cfg = REPO_CONFIGS[repo_name]
    root = _worktree_root()
    repo_abs = os.path.join(root, cfg["repo_dir"])
    harness_c = os.path.join(repo_abs, "test", "edge_exhaust.c")
    if not os.path.isfile(harness_c):
        print(f"edge_matrix: harness not found for '{repo_name}': {harness_c}", file=sys.stderr)
        return 1

    def _repo_inc_flags(target_abs: str, target_cfg: Dict[str, Any] | None) -> List[str]:
        flags: List[str] = ["-iquote", target_abs]
        if target_cfg:
            for sub in target_cfg.get("extra_includes", []):
                flags.extend(["-iquote", os.path.join(target_abs, sub)])
        flags.extend([
            "-iquote", os.path.join(root, "lib"),
            "-iquote", os.path.join(root, "vex"),
            "-iquote", os.path.join(root, "vex", "graphvex"),
        ])
        if target_cfg:
            for d in reversed(target_cfg.get("deps", [])):
                d_abs = os.path.join(root, d)
                if d_abs != target_abs:
                    flags.extend(["-iquote", d_abs])
                    d_cfg = next((c for c in REPO_CONFIGS.values() if c["repo_dir"] == d), None)
                    if d_cfg:
                        for sub in d_cfg.get("extra_includes", []):
                            flags.extend(["-iquote", os.path.join(d_abs, sub)])
        return flags

    def _compile_unit(src: str, unit_inc: List[str], mode: str) -> Tuple[int, str, str]:
        cache_dir = f"/tmp/edge_matrix_obj_{mode}"
        os.makedirs(cache_dir, exist_ok=True)
        rel = os.path.relpath(src, root)
        obj = os.path.join(cache_dir, re.sub(r"[^a-zA-Z0-9_.-]+", "_", rel) + ".o")
        if os.path.isfile(obj) and os.path.getmtime(obj) >= os.path.getmtime(src):
            return 0, obj, ""
        cmd = ["clang", "-std=gnu23", "-g", "-O1"]
        if mode == "asan":
            cmd.extend(["-fsanitize=address,undefined", "-fno-omit-frame-pointer"])
        cmd.extend([*unit_inc, "-c", src, "-o", obj])
        r = subprocess.run(cmd, capture_output=True, text=True)
        return r.returncode, obj, r.stderr

    inc_flags: List[str] = ["-iquote", os.path.join(repo_abs, "test")] + _repo_inc_flags(repo_abs, cfg)

    unit_groups: List[Tuple[List[str], List[str]]] = []
    lib_abs = os.path.join(root, "lib")
    unit_groups.append((_collect_dir_sources(lib_abs, include_objc=False), _repo_inc_flags(lib_abs, None)))

    seen_dirs: set[str] = set()
    for dep in cfg["deps"]:
        dep_abs = os.path.join(root, dep)
        if dep_abs not in seen_dirs:
            seen_dirs.add(dep_abs)
            dep_cfg = next((c for c in REPO_CONFIGS.values() if c["repo_dir"] == dep), None)
            dep_objc = bool(dep_cfg["objc"]) if dep_cfg else False
            dep_ex = dep_cfg["exclude_patterns"] if dep_cfg else ["/example/", "/examples/", "/benchmarks/", "/cli/"]
            unit_groups.append((
                _collect_dir_sources(dep_abs, include_objc=dep_objc, exclude_patterns=dep_ex),
                _repo_inc_flags(dep_abs, dep_cfg),
            ))

    unit_groups.append((
        _collect_dir_sources(repo_abs, include_objc=bool(cfg["objc"]), exclude_patterns=cfg["exclude_patterns"]),
        _repo_inc_flags(repo_abs, cfg),
    ))

    fw_flags: List[str] = []
    if sys.platform == "darwin":
        for fw in cfg.get("frameworks", []):
            fw_flags.extend(["-framework", fw])
    fw_flags.extend(cfg.get("libs", []))

    slug = _repo_slug(repo_name)
    strict_obj = f"/tmp/edge_exhaust_{slug}_strict.o"
    asan_obj = f"/tmp/edge_exhaust_{slug}_asan.o"
    strict_bin = f"/tmp/edge_exhaust_{slug}_strict"
    asan_bin = f"/tmp/edge_exhaust_{slug}_asan"

    strict_compile_cmd = [
        "clang", "-std=gnu23", "-Wall", "-Wextra", "-Werror",
        "-DEDGE_EXHAUST_STANDALONE",
        *inc_flags, "-c", harness_c, "-o", strict_obj,
    ]
    res = subprocess.run(strict_compile_cmd, capture_output=True, text=True)
    if res.returncode != 0:
        print(f"edge_matrix --run-repo {repo_name}: strict C23 compile FAILED", file=sys.stderr)
        print(res.stderr, file=sys.stderr)
        return res.returncode

    strict_objs: List[str] = [strict_obj]
    seen_files: set[str] = set()
    for srcs, uinc in unit_groups:
        for p in srcs:
            if p in seen_files:
                continue
            seen_files.add(p)
            rc, obj, err = _compile_unit(p, uinc, "strict")
            if rc != 0:
                print(f"edge_matrix --run-repo {repo_name}: strict C23 dep compile FAILED ({p})", file=sys.stderr)
                print(err, file=sys.stderr)
                return rc
            strict_objs.append(obj)

    strict_link_cmd = ["clang", "-std=gnu23", "-g", "-O1", *strict_objs, *fw_flags, "-lm", "-lpthread", "-o", strict_bin]
    res = subprocess.run(strict_link_cmd, capture_output=True, text=True)
    if res.returncode != 0:
        print(f"edge_matrix --run-repo {repo_name}: strict C23 link FAILED", file=sys.stderr)
        print(res.stderr, file=sys.stderr)
        return res.returncode

    asan_compile_cmd = [
        "clang", "-std=gnu23", "-g", "-O1",
        "-fsanitize=address,undefined", "-fno-omit-frame-pointer",
        "-DEDGE_EXHAUST_STANDALONE",
        *inc_flags, "-c", harness_c, "-o", asan_obj,
    ]
    res = subprocess.run(asan_compile_cmd, capture_output=True, text=True)
    if res.returncode != 0:
        print(f"edge_matrix --run-repo {repo_name}: ASan+UBSan compile FAILED", file=sys.stderr)
        print(res.stderr, file=sys.stderr)
        return res.returncode

    asan_objs: List[str] = [asan_obj]
    seen_files_asan: set[str] = set()
    for srcs, uinc in unit_groups:
        for p in srcs:
            if p in seen_files_asan:
                continue
            seen_files_asan.add(p)
            rc, obj, err = _compile_unit(p, uinc, "asan")
            if rc != 0:
                print(f"edge_matrix --run-repo {repo_name}: ASan+UBSan dep compile FAILED ({p})", file=sys.stderr)
                print(err, file=sys.stderr)
                return rc
            asan_objs.append(obj)

    asan_link_cmd = [
        "clang", "-std=gnu23", "-g", "-O1",
        "-fsanitize=address,undefined", "-fno-omit-frame-pointer",
        *asan_objs, *fw_flags, "-lm", "-lpthread", "-o", asan_bin,
    ]
    res = subprocess.run(asan_link_cmd, capture_output=True, text=True)
    if res.returncode != 0:
        print(f"edge_matrix --run-repo {repo_name}: ASan+UBSan link FAILED", file=sys.stderr)
        print(res.stderr, file=sys.stderr)
        return res.returncode

    env = os.environ.copy()
    env["ASAN_OPTIONS"] = "detect_leaks=0:abort_on_error=0:handle_abort=0"

    for mode_label, binary in [("strict-C23", strict_bin), ("ASan+UBSan", asan_bin)]:
        for s in seeds:
            run = subprocess.run([binary, "--edge-seed", str(s)], capture_output=True, text=True, env=env)
            if run.returncode != 0:
                print(f"edge_matrix --run-repo {repo_name}: FAIL ({mode_label}, seed={s}, exit={run.returncode})", file=sys.stderr)
                if run.stdout:
                    print(run.stdout)
                if run.stderr:
                    print(run.stderr, file=sys.stderr)
                return run.returncode

    print(f"edge_matrix --run-repo {repo_name}: PASS (strict-C23 + ASan+UBSan, seeds={seeds})")
    return 0


def run_asan_re_test() -> int:
    root = _worktree_root()
    out_bin = "/tmp/re_test_asan"
    lib_srcs = _collect_dir_sources(os.path.join(root, "lib"), include_objc=False)
    re_srcs = _collect_dir_sources(
        os.path.join(root, "vex", "re"),
        include_objc=False,
        exclude_patterns=["/examples/", "/benchmarks/"],
    )
    re_srcs.append(os.path.join(root, "vex/re/test/re_test.c"))
    fw = ["-framework", "CoreFoundation", "-framework", "CoreServices"] if sys.platform == "darwin" else []
    cmd = [
        "clang", "-std=gnu23", "-g", "-O1", "-fsanitize=address,undefined",
        "-fno-omit-frame-pointer",
        "-iquote", os.path.join(root, "lib"),
        "-iquote", os.path.join(root, "vex/re"),
        "-iquote", os.path.join(root, "vex"),
        "-I", os.path.join(root, "vex/re"),
        *lib_srcs, *re_srcs, *fw, "-lm", "-lpthread", "-o", out_bin,
    ]
    res = subprocess.run(cmd, capture_output=True, text=True)
    if res.returncode != 0:
        print("edge_matrix --asan: build failed", file=sys.stderr)
        print(res.stderr, file=sys.stderr)
        return res.returncode
    run = subprocess.run([out_bin], capture_output=True, text=True)
    print(run.stdout)
    if run.returncode != 0:
        print(run.stderr, file=sys.stderr)
        return run.returncode
    print("edge_matrix --asan: PASS (ASan+UBSan re_test)")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="(2 + e)^k edge-case matrix generator & runner")
    ap.add_argument("--preset", default="all", choices=list(PRESETS.keys()) + ["all"])
    ap.add_argument("--spec", help="Optional JSON spec mapping axis -> [states]")
    ap.add_argument("--seed", type=int, default=20261126)
    ap.add_argument("--samples", type=int, default=64)
    ap.add_argument("--report", action="store_true")
    ap.add_argument("--emit-json", help="Write generated matrix JSON to path")
    ap.add_argument("--emit-c", help="Emit C23 header with t=2 pairwise covering array for --preset")
    ap.add_argument("--guard", help="Header include guard macro for --emit-c")
    ap.add_argument("--struct", dest="struct_name", help="C struct name for --emit-c")
    ap.add_argument("--symbol", help="Static array symbol name for --emit-c")
    ap.add_argument("--count-macro", help="Optional pairwise count macro name for --emit-c")
    ap.add_argument("--self-test", action="store_true")
    ap.add_argument("--run-demo", help="Run DarlingDemo --headless --edge-seed across seeds")
    ap.add_argument("--run-repo", help="Build and run strict C23 + ASan+UBSan edge_exhaust for one repo")
    ap.add_argument("--run-all", action="store_true", help="Build and run strict C23 + ASan+UBSan edge_exhaust for all wired repos")
    ap.add_argument("--asan", action="store_true", help="Build and run ASan+UBSan re_test")
    args = ap.parse_args()

    if args.spec:
        with open(args.spec, "r", encoding="utf-8") as f:
            specs = {"custom": json.load(f)}
    elif args.preset == "all":
        specs = PRESETS
    else:
        specs = {args.preset: PRESETS[args.preset]}

    payload = {}
    for name, axes in specs.items():
        full_sz = space_size(axes)
        exact_2k = generate_2k(axes)
        pairwise = generate_pairwise(axes, seed=args.seed)
        chaos = generate_chaos(axes, seed=args.seed, samples=args.samples)
        ok_pw = verify_pairwise_coverage(axes, pairwise)
        if args.self_test and not ok_pw:
            print(f"edge_matrix: FAIL pairwise coverage on preset '{name}'", file=sys.stderr)
            return 1
        payload[name] = {
            "axes": len(axes),
            "full_space": full_sz,
            "exact_2k_count": len(exact_2k),
            "pairwise_count": len(pairwise),
            "chaos_count": len(chaos),
            "pairwise_complete": ok_pw,
            "exact_2k": exact_2k,
            "pairwise": pairwise,
            "chaos": chaos,
        }
        if args.report or args.self_test:
            print(
                f"{name:18s} | k={len(axes)} | (2+e)^k={full_sz:7d} | "
                f"2^k={len(exact_2k):3d} | t=2 pairwise={len(pairwise):3d} (100%={ok_pw}) | "
                f"chaos={len(chaos)}"
            )

    if args.emit_json:
        with open(args.emit_json, "w", encoding="utf-8") as f:
            json.dump(payload, f, indent=2)

    if args.emit_c:
        emit_name = "transforms" if args.preset == "all" else args.preset
        emit_axes = specs[emit_name] if emit_name in specs else PRESETS[emit_name]
        emit_rows = generate_pairwise(emit_axes, seed=args.seed)
        emit_c_header(
            args.emit_c,
            emit_name,
            emit_axes,
            emit_rows,
            guard=args.guard,
            struct_name=args.struct_name,
            symbol=args.symbol,
            count_macro=args.count_macro,
        )
        print(f"edge_matrix: emitted {len(emit_rows)} pairwise vectors for '{emit_name}' to {args.emit_c}")

    if args.asan:
        rc = run_asan_re_test()
        if rc != 0:
            return rc

    seeds = [args.seed, args.seed + 1, args.seed + 77]

    if args.run_repo:
        rc = run_repo_exhaust(args.run_repo, seeds)
        if rc != 0:
            return rc

    if args.run_all:
        root = _worktree_root()
        ran = 0
        failed_repos: List[str] = []
        for repo_name, cfg in REPO_CONFIGS.items():
            harness_c = os.path.join(root, cfg["repo_dir"], "test", "edge_exhaust.c")
            if not os.path.isfile(harness_c):
                continue
            rc = run_repo_exhaust(repo_name, seeds)
            if rc != 0:
                failed_repos.append(repo_name)
            ran += 1
        if failed_repos:
            print(f"edge_matrix --run-all: FAILED {len(failed_repos)}/{ran} repos: {', '.join(failed_repos)}", file=sys.stderr)
            return 1
        print(f"edge_matrix --run-all: PASS ({ran} repos)")

    if args.run_demo:
        for s in seeds:
            cmd = [args.run_demo, "--headless", "--edge-seed", str(s)]
            res = subprocess.run(cmd, capture_output=True, text=True)
            if res.returncode != 0:
                print(f"edge_matrix: FAIL on seed {s} (exit={res.returncode})", file=sys.stderr)
                print(res.stdout)
                print(res.stderr, file=sys.stderr)
                return res.returncode
            print(f"edge_matrix: PASS {args.run_demo} --headless --edge-seed {s}")

    if args.self_test:
        print("edge_matrix: self-test PASS")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
