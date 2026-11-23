#!/usr/bin/env python3
"""
tools/python/alloc_gate.py, the Relational Memory Law, executed.

The engine owns every runtime byte. `Memory_alloc`, `MemoryArena_alloc` and
`Transient_alloc` are the only allocation entry points, and bare libc
allocation outside the engine's own implementation is a defect.

This tool turns that sentence into a strict zero-allocation gate:

    alloc_gate.py scan            per-repository counts, human readable
    alloc_gate.py check           fail on any bare libc allocation outside mem.c

What counts as a hit:
  * a call to malloc, calloc, realloc, free, strdup, strndup, posix_memalign,
    aligned_alloc or alloca;
  * that is not the tail of a longer identifier (`Memory_free`, `Panel_free`),
    a member access (`p->free`, `x.free`) or a comment line;
  * in a `.c`, `.m` or `.h` file under a repository (including `test/`);
  * and outside the engine allocator itself, which is the one exempt path.

Rust `Box`/`Vec`/`String` are outside this tool's reach by design: they are not
C calls. The law binds them too; the check does not.
"""

import argparse
import json
import re
import sys
from pathlib import Path

WORKTREE = Path(__file__).resolve().parents[2]
OWNER = "re/nio/mem.c"
MANIFEST = WORKTREE / "tools/platforms.json"

# The banned entry points. The lookbehind rejects `Memory_free(`,
# `Panel_free(`, `p->free(` and `x.free(`, those are the ecosystem's own
# class operations, not the libc call this law bans.
BANNED = re.compile(
    r"(?<![\w.>])(malloc|calloc|realloc|free|strdup|strndup|"
    r"posix_memalign|aligned_alloc|alloca)\s*\("
)

SKIP_PREFIXES = ("//", "*", "/*", "#")


def tooling_repos() -> set[str]:
    """Repositories the manifest marks `allocExempt` (the named exception).

    The law binds the RUNTIME. A standalone tool that runs one-shot and exits
    satisfies all four exemption criteria, no daemon, no hosted image, no
    memory crossing a module boundary, no lifetime past one command, so libc
    is correct there and an arena would buy nothing. The flag is explicit and
    independent of `role`: a tool that loads a dynamic image is not exempt.
    """
    if not MANIFEST.is_file():
        return set()
    try:
        repos = json.loads(MANIFEST.read_text(encoding="utf-8")).get("repos", {})
    except (OSError, ValueError):
        return set()
    return {key.split("/")[-1] for key, value in repos.items()
            if value.get("allocExempt") is True}

SOURCE_SUFFIXES = (".c", ".m", ".h")


def repo_of(path: Path) -> str:
    """Repository key for a source path: `vex/<repo>` → `<repo>`, lib/ → lib, tools/ → root."""
    parts = path.parts
    if len(parts) >= 2 and parts[0] == "vex":
        return parts[1]
    if len(parts) >= 1 and parts[0] == "lib":
        return "lib"
    return "(worktree)"


def is_skipped(path: Path) -> bool:
    text = path.as_posix()
    return "/.git/" in text or "_resources/" in text


def scan_file(path: Path) -> list[tuple[int, str]]:
    """Bare libc allocation calls in one file, as (line number, line)."""
    hits = []
    try:
        lines = path.read_text(errors="ignore").splitlines()
    except OSError:
        return hits
    for number, line in enumerate(lines, start=1):
        if line.lstrip().startswith(SKIP_PREFIXES):
            continue
        if BANNED.search(line):
            hits.append((number, line.strip()))
    return hits


EXEMPT_TOOLING = tooling_repos()


def scan_tree() -> dict[str, list[tuple[int, str]]]:
    """Every hit, grouped by file path (the baseline's unit of record).

    Per-file, not per-repository: a count alone cannot say WHICH lines are new,
    and a gate that cannot point at the offending line is a gate people argue
    with instead of fixing.
    """
    found: dict[str, list[tuple[int, str]]] = {}
    roots = [WORKTREE / "lib", WORKTREE / "vex", WORKTREE / "tools"]
    for root in roots:
        if not root.is_dir():
            continue
        for path in root.rglob("*"):
            if path.suffix not in SOURCE_SUFFIXES or not path.is_file():
                continue
            rel = path.relative_to(WORKTREE)
            if is_skipped(rel) or repo_of(rel) in EXEMPT_TOOLING:
                continue
            hits = scan_file(path)
            if hits:
                found[rel.as_posix()] = hits
    return found


def cmd_scan() -> int:
    found = scan_tree()
    per_repo: dict[str, int] = {}
    for path_text, hits in found.items():
        per_repo[repo_of(Path(path_text))] = per_repo.get(repo_of(Path(path_text)), 0) + len(hits)
    width = max((len(name) for name in per_repo), default=10)
    for name in sorted(per_repo):
        print(f"  {name:<{width}}  {per_repo[name]}")
    print(f"  {'total':<{width}}  {sum(per_repo.values())}")
    return 0


def cmd_check() -> int:
    found = scan_tree()
    if not found:
        print("  0 bare libc allocation calls in 0 files")
        return 0

    for path_text in sorted(found):
        hits = found[path_text]
        print(f"  FAIL {path_text}: {len(hits)} bare libc allocation call(s)")
        for number, line in hits:
            print(f"       {path_text}:{number}: {line}")
    print()
    print("  The Relational Memory Law bans libc allocation outside")
    print(f"  {OWNER}. Route allocations through Memory_alloc /")
    print("  MemoryArena_alloc / Transient_alloc.")
    return 1


def main() -> int:
    parser = argparse.ArgumentParser(description="Relational Memory Law gate")
    parser.add_argument("command", choices=("scan", "check"))
    arguments = parser.parse_args()

    if arguments.command == "scan":
        return cmd_scan()
    return cmd_check()


if __name__ == "__main__":
    sys.exit(main())
