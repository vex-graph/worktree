#!/usr/bin/env python3
"""
edge_matrix.py -- (2 + e)^k combinatorial edge-case & exhaustion generator,
C vector emitter, ASan+UBSan runner, and headless driver for vexgraph/darling.
"""

import argparse
import itertools
import json
import os
import random
import subprocess
import sys
from typing import Dict, List, Tuple


PRESETS: Dict[str, Dict[str, List[str]]] = {
    "transforms": {
        "location_anchor": ["off", "on", "neg_offset", "nan_offset"],
        "scale_xy": ["off", "on", "zero", "negative_mirror", "nan", "inf"],
        "ui_scale": ["off", "on", "tiny_0.05", "huge_16", "zero", "neg", "nan"],
        "rot_z": ["off", "on", "360_wrap", "neg_720", "nan"],
        "rot_xy_persp": ["off", "on", "90deg_edge", "zero_persp", "nan"],
        "nested_clip": ["off", "on", "zero_size_clip", "deep_5"],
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


def emit_c_header(path: str, axes: Dict[str, List[str]], rows: List[Dict[str, str]]) -> None:
    names = list(axes.keys())
    lines = [
        "#ifndef DARLING_TEST_EDGE_MATRIX_VECTORS_H",
        "#define DARLING_TEST_EDGE_MATRIX_VECTORS_H",
        "",
        "#include \"vex.h\"",
        "",
        f"#define EDGE_TRANSFORM_PAIRWISE_COUNT {len(rows)}u",
        "",
        "typedef struct EdgeTransformVector {",
        "    u8 locationMode;",
        "    u8 scaleMode;",
        "    u8 uiScaleMode;",
        "    u8 rotZMode;",
        "    u8 rotXYMode;",
        "    u8 clipMode;",
        "} EdgeTransformVector;",
        "",
        "static const EdgeTransformVector g_edgeTransformPairwise[EDGE_TRANSFORM_PAIRWISE_COUNT] = {",
    ]
    for idx, row in enumerate(rows):
        vals = [str(axes[n].index(row[n])) for n in names]
        comma = "," if idx + 1 < len(rows) else ""
        lines.append(f"    {{ {', '.join(vals)} }}{comma}")
    lines.extend(["};", "", "#endif", ""])
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines))


def run_asan_re_test() -> int:
    import glob
    root = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
    out_bin = "/tmp/re_test_asan"
    lib_srcs = [
        p for p in sorted(glob.glob(os.path.join(root, "lib", "**", "*.c"), recursive=True))
        if "/test/" not in p and "/tests/" not in p
    ]
    re_all = sorted(glob.glob(os.path.join(root, "vex", "re", "**", "*.c"), recursive=True))
    re_srcs = [
        p for p in re_all
        if "/test/" not in p and "/tests/" not in p and "/examples/" not in p and "/benchmarks/" not in p
    ]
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
    ap.add_argument("--emit-c", help="Emit C header with transforms t=2 pairwise covering array")
    ap.add_argument("--self-test", action="store_true")
    ap.add_argument("--run-demo", help="Run DarlingDemo --headless --edge-seed across seeds")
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
                f"{name:16s} | k={len(axes)} | (2+e)^k={full_sz:7d} | "
                f"2^k={len(exact_2k):3d} | t=2 pairwise={len(pairwise):3d} (100%={ok_pw}) | "
                f"chaos={len(chaos)}"
            )

    if args.emit_json:
        with open(args.emit_json, "w", encoding="utf-8") as f:
            json.dump(payload, f, indent=2)

    if args.emit_c:
        t_axes = PRESETS["transforms"]
        t_rows = generate_pairwise(t_axes, seed=args.seed)
        emit_c_header(args.emit_c, t_axes, t_rows)
        print(f"edge_matrix: emitted {len(t_rows)} pairwise vectors to {args.emit_c}")

    if args.asan:
        rc = run_asan_re_test()
        if rc != 0:
            return rc

    if args.run_demo:
        seeds = [args.seed, args.seed + 1, args.seed + 77]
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
