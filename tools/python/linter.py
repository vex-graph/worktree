#!/usr/bin/env python3
"""
tools/linter.py, automated style & architectural compliance checker for vexgraph.

Enforces laws codified in `PREFERENCES.md` (cite laws by Title, never number):
  - the Semantic Consistency Law: no arrow sugar, cast/pointer spelling,
    access depth, `nullptr` instead of `NULL`
  - the Comment & Documentation Placement Law: zero comments inside function bodies
  - the Vertical Integration Law: no upstream layer inversions
  - the Canonical Include Paths Law: no '../' parent traversal
  - the Living Documentation Law: `;;OVERVIEW` and `;;DEFINITION` on .c/.m
  - the No Section Sign Law: no U+00A7 in tracked text
  - the Two-Semicolon Annotation Style Law: markers start with `;;`

The linter is read-only. `--fix` is the sole mutating mode and it only rewrites
the mechanical subset (arrows, casts, `NULL`, control-flow spacing); it never
reflows layout. Structural arrangement lives in `tools/arrange.py`.

CI runs the linter strictly with zero baseline debt:
  python3 tools/python/linter.py --no-color lib vex tools
"""

import argparse
import json
import os
import re
import sys
from collections import Counter

# Terminal colors; disabled when stdout is not a tty or --no-color is passed.
_USE_COLOR = sys.stdout.isatty()

RED = "\033[31m" if _USE_COLOR else ""
GREEN = "\033[32m" if _USE_COLOR else ""
YELLOW = "\033[33m" if _USE_COLOR else ""
CYAN = "\033[36m" if _USE_COLOR else ""
BOLD = "\033[1m" if _USE_COLOR else ""
RESET = "\033[0m" if _USE_COLOR else ""

DEFAULT_ROOTS = (
    "vex",
    "tools",
)

# Roots whose text is scanned for the No Section Sign Law, beyond the source roots.
TEXT_ROOTS = ("../metadata/gists", ".github", "tools")

EXCLUDE_DIRS = {
    ".git", ".idea", "build", "build-debug", "build-release",
    "cmake-build-debug", "cmake-build-release", "_build", "_out", "spv",
    "build-spoke", "build-vexspoke", "_trash", "_notes", "node_modules",
}
EXCLUDE_FILES = {"stb_truetype.h"}

SOURCE_SUFFIXES = (".c", ".h", ".m", ".mm")
TEXT_SUFFIXES = (
    ".c", ".h", ".m", ".mm", ".cc", ".cpp", ".hpp", ".rs", ".py", ".ts",
    ".md", ".txt", ".json", ".yml", ".yaml", ".toml", ".sh", ".cmake",
    ".js", ".html", ".css", ".sql", ".java", ".go", ".zig", ".swift",
)

SECTION_SIGN = "\u00a7"
NON_ASCII_DASHES = ("\u2014", "\u2013")


def strip_comments_and_strings(line, in_multiline_comment):
    """Return (code, state): comments removed, literals blanked, same length."""
    out = []
    i = 0
    n = len(line)

    while i < n:
        if in_multiline_comment:
            end = line.find("*/", i)
            if end != -1:
                in_multiline_comment = False
                i = end + 2
                continue
            break

        if i + 1 < n and line[i:i + 2] == "/*":
            in_multiline_comment = True
            i += 2
            continue

        if i + 1 < n and line[i:i + 2] == "//":
            break

        if line[i] == '"':
            i += 1
            while i < n and line[i] != '"':
                i += 2 if line[i] == "\\" else 1
            i += 1
            out.append('""')
            continue

        if line[i] == "'":
            i += 1
            while i < n and line[i] != "'":
                i += 2 if line[i] == "\\" else 1
            i += 1
            out.append("''")
            continue

        out.append(line[i])
        i += 1

    return "".join(out), in_multiline_comment


def extract_comments_outside_strings(line, in_multiline_comment):
    """Return comment text on `line` outside string/char literals."""
    out = []
    i = 0
    n = len(line)
    in_ml = in_multiline_comment

    while i < n:
        if in_ml:
            end = line.find("*/", i)
            if end != -1:
                out.append(line[i:end])
                out.append(" ")
                in_ml = False
                i = end + 2
                continue
            out.append(line[i:])
            break

        if i + 1 < n and line[i:i + 2] == "/*":
            in_ml = True
            i += 2
            continue

        if i + 1 < n and line[i:i + 2] == "//":
            out.append(line[i + 2:])
            break

        if line[i] in ('"', "'"):
            quote = line[i]
            i += 1
            while i < n and line[i] != quote:
                i += 2 if line[i] == "\\" else 1
            i += 1
            continue

        i += 1

    return "".join(out)


def has_comment_outside_strings(line, in_multiline_comment):
    """True when `line` contains a // or /* comment outside string/char literals."""
    if in_multiline_comment:
        return True
    i = 0
    n = len(line)
    while i < n:
        if i + 1 < n and line[i:i + 2] in ("//", "/*"):
            return True
        if line[i] in ('"', "'"):
            quote = line[i]
            i += 1
            while i < n and line[i] != quote:
                i += 2 if line[i] == "\\" else 1
            i += 1
            continue
        i += 1
    return False


def find_line_comment(line, in_multiline_comment):
    """Return index of '//' outside strings, char literals, and /* ... */ comments, or -1."""
    i = 0
    n = len(line)
    in_ml = in_multiline_comment
    while i < n:
        if in_ml:
            end = line.find("*/", i)
            if end == -1:
                return -1
            in_ml = False
            i = end + 2
            continue
        if i + 1 < n and line[i:i + 2] == "/*":
            end = line.find("*/", i + 2)
            if end == -1:
                return -1
            i = end + 2
            continue
        if i + 1 < n and line[i:i + 2] == "//":
            return i
        if line[i] in ('"', "'"):
            quote = line[i]
            i += 1
            while i < n and line[i] != quote:
                i += 2 if line[i] == "\\" else 1
            i += 1
            continue
        i += 1
    return -1


def has_non_ascii_dash_outside_strings(line):
    """True when `line` contains an em-dash or en-dash outside string/char literals."""
    if not any(d in line for d in NON_ASCII_DASHES):
        return False
    i = 0
    n = len(line)
    while i < n:
        if line[i] in ('"', "'"):
            quote = line[i]
            i += 1
            while i < n and line[i] != quote:
                i += 2 if line[i] == "\\" else 1
            i += 1
            continue
        if line[i] in NON_ASCII_DASHES:
            return True
        i += 1
    return False


def replace_non_ascii_dashes_outside_strings(line):
    """Replace em-dashes and en-dashes with '--' outside string/char literals."""
    out = []
    i = 0
    n = len(line)
    while i < n:
        if line[i] in ('"', "'"):
            quote = line[i]
            j = i + 1
            while j < n and line[j] != quote:
                j += 2 if line[j] == "\\" else 1
            j += 1
            out.append(line[i:j])
            i = j
            continue
        if line[i] in NON_ASCII_DASHES:
            out.append("--")
        else:
            out.append(line[i])
        i += 1
    return "".join(out)


def is_one_liner_function(code, depth):
    """True when a file-scope function definition puts its entire { ... } body on one line."""
    if depth != 0 or "{" not in code or "}" not in code:
        return False
    stripped = code.lstrip()
    if not stripped or stripped.startswith("#"):
        return False
    if re.match(r"^(?:typedef|struct|union|enum)\b", stripped):
        return False
    before_brace = code.split("{", 1)[0]
    if "=" in before_brace or ")" not in before_brace:
        return False
    m = RE_ACCESSOR_DEF.match(before_brace)
    if not m or m.group(1) in CONTROL_WORDS:
        return False
    return True


def is_one_liner_conditional(code, depth):
    """True when an if/else conditional puts a statement on the same line."""
    if depth <= 0:
        return False
    stripped = code.lstrip()
    if not stripped or stripped.startswith("#"):
        return False
    m_if = re.match(r"^(?:else\s+)?if\s*\(", stripped)
    if m_if:
        open_idx = stripped.find("(", m_if.start())
        paren = 0
        close_idx = -1
        for idx in range(open_idx, len(stripped)):
            if stripped[idx] == "(":
                paren += 1
            elif stripped[idx] == ")":
                paren -= 1
                if paren == 0:
                    close_idx = idx
                    break
        if close_idx == -1:
            return False
        tail = stripped[close_idx + 1:].strip()
        return bool(tail) and not tail.startswith("{")
    m_else = re.match(r"^else\b(?!\s+if\b)", stripped)
    if m_else:
        tail = stripped[m_else.end():].strip()
        return bool(tail) and not tail.startswith("{")
    return False


def expand_one_liner_conditional(raw_line):
    """Expand 'if (...) stmt;' or 'else stmt;' onto two indented lines."""
    if "//" in raw_line or "/*" in raw_line:
        return None
    indent = raw_line[:len(raw_line) - len(raw_line.lstrip(" \t"))]
    stripped = raw_line.lstrip(" \t").rstrip("\r\n")
    m_if = re.match(r"^(?:else\s+)?if\s*\(", stripped)
    if m_if:
        open_idx = stripped.find("(", m_if.start())
        paren = 0
        close_idx = -1
        i = open_idx
        n = len(stripped)
        while i < n:
            ch = stripped[i]
            if ch in ('"', "'"):
                q = ch
                i += 1
                while i < n and stripped[i] != q:
                    i += 2 if stripped[i] == "\\" else 1
                i += 1
                continue
            if ch == "(":
                paren += 1
            elif ch == ")":
                paren -= 1
                if paren == 0:
                    close_idx = i
                    break
            i += 1
        if close_idx == -1:
            return None
        header = stripped[:close_idx + 1].rstrip()
        tail = stripped[close_idx + 1:].strip()
        if not tail or tail.startswith("{"):
            return None
        inner_line = f"{indent}    {tail}\n"
        if is_one_liner_conditional(tail, 1):
            nested = expand_one_liner_conditional(inner_line)
            if nested is not None:
                return f"{indent}{header}\n{nested}"
        return f"{indent}{header}\n{inner_line}"
    m_else = re.match(r"^else\b(?!\s+if\b)", stripped)
    if m_else:
        tail = stripped[m_else.end():].strip()
        if not tail or tail.startswith("{"):
            return None
        inner_line = f"{indent}    {tail}\n"
        if is_one_liner_conditional(tail, 1):
            nested = expand_one_liner_conditional(inner_line)
            if nested is not None:
                return f"{indent}else\n{nested}"
        return f"{indent}else\n{inner_line}"
    return None


def split_top_level_statements(body):
    """Split a single-line function body into top-level statements by ';'."""
    stmts = []
    buf = []
    paren = 0
    brace = 0
    i = 0
    n = len(body)
    while i < n:
        ch = body[i]
        if ch in ('"', "'"):
            q = ch
            j = i + 1
            while j < n and body[j] != q:
                j += 2 if body[j] == "\\" else 1
            j += 1
            buf.append(body[i:j])
            i = j
            continue
        if ch == "(":
            paren += 1
        elif ch == ")":
            paren -= 1
        elif ch == "{":
            brace += 1
        elif ch == "}":
            brace -= 1
        buf.append(ch)
        if ch == ";" and paren == 0 and brace == 0:
            stmt = "".join(buf).strip()
            if stmt:
                stmts.append(stmt)
            buf = []
        i += 1
    rem = "".join(buf).strip()
    if rem:
        return None
    return stmts


def expand_one_liner_function(raw_line):
    """Expand a single-line function definition into multi-line form, expanding inner ifs."""
    if "//" in raw_line or "/*" in raw_line:
        return None
    indent = raw_line[:len(raw_line) - len(raw_line.lstrip(" \t"))]
    stripped = raw_line.rstrip("\r\n")
    open_idx = -1
    close_idx = -1
    i = 0
    n = len(stripped)
    while i < n:
        ch = stripped[i]
        if ch in ('"', "'"):
            q = ch
            i += 1
            while i < n and stripped[i] != q:
                i += 2 if stripped[i] == "\\" else 1
            i += 1
            continue
        if ch == "{" and open_idx == -1:
            open_idx = i
        elif ch == "}":
            close_idx = i
        i += 1
    if open_idx == -1 or close_idx == -1 or close_idx <= open_idx:
        return None
    if stripped[close_idx + 1:].strip():
        return None
    header = stripped[:open_idx].rstrip()
    body = stripped[open_idx + 1:close_idx].strip()
    if not body:
        return f"{header}\n{indent}{{\n{indent}}}\n"
    stmts = split_top_level_statements(body)
    if stmts is None:
        return None
    out_lines = [f"{header}\n", f"{indent}{{\n"]
    prev_was_cond = False
    for idx, stmt in enumerate(stmts):
        if idx > 0 and prev_was_cond:
            out_lines.append("\n")
        if is_one_liner_conditional(stmt, 1):
            expanded = expand_one_liner_conditional(f"{indent}    {stmt}\n")
            if expanded is None:
                return None
            out_lines.append(expanded)
            prev_was_cond = True
        else:
            out_lines.append(f"{indent}    {stmt}\n")
            prev_was_cond = False
    out_lines.append(f"{indent}}}\n")
    return "".join(out_lines)


def rewrite_code(line, in_multiline_comment, transform):
    """Apply `transform` to code spans only, leaving comments and literals exact."""
    pieces = []
    code = []
    i = 0
    n = len(line)

    def flush():
        if code:
            pieces.append(transform("".join(code)))
            code.clear()

    while i < n:
        if in_multiline_comment:
            end = line.find("*/", i)
            if end == -1:
                pieces.append(line[i:])
                i = n
            else:
                pieces.append(line[i:end + 2])
                i = end + 2
                in_multiline_comment = False
            continue

        if i + 1 < n and line[i:i + 2] == "/*":
            flush()
            end = line.find("*/", i + 2)
            if end == -1:
                pieces.append(line[i:])
                in_multiline_comment = True
                i = n
            else:
                pieces.append(line[i:end + 2])
                i = end + 2
            continue

        if i + 1 < n and line[i:i + 2] == "//":
            flush()
            pieces.append(line[i:])
            i = n
            continue

        if line[i] == '"' or line[i] == "'":
            quote = line[i]
            flush()
            j = i + 1
            while j < n:
                if line[j] == "\\":
                    j += 2
                elif line[j] == quote:
                    j += 1
                    break
                else:
                    j += 1
            pieces.append(line[i:j])
            i = j
            continue

        code.append(line[i])
        i += 1

    flush()
    return "".join(pieces), in_multiline_comment


def find_lhs_backwards(s, arrow_pos):
    """Find the start index of the LHS postfix-expression for -> at arrow_pos."""
    i = arrow_pos - 1
    while i >= 0 and s[i].isspace():
        i -= 1
    if i < 0:
        return arrow_pos

    while i >= 0:
        if s[i] == "]":
            depth = 1
            i -= 1
            while i >= 0 and depth > 0:
                if s[i] == "]":
                    depth += 1
                elif s[i] == "[":
                    depth -= 1
                i -= 1
            while i >= 0 and s[i].isspace():
                i -= 1
            continue
        elif s[i] == ")":
            depth = 1
            i -= 1
            while i >= 0 and depth > 0:
                if s[i] == ")":
                    depth += 1
                elif s[i] == "(":
                    depth -= 1
                i -= 1
            while i >= 0 and s[i].isspace():
                i -= 1
            if i >= 0 and (s[i].isalnum() or s[i] == "_"):
                while i >= 0 and (s[i].isalnum() or s[i] == "_"):
                    i -= 1
                while i >= 0 and s[i].isspace():
                    i -= 1
            continue
        elif s[i].isalnum() or s[i] == "_":
            while i >= 0 and (s[i].isalnum() or s[i] == "_"):
                i -= 1
            tmp = i
            while tmp >= 0 and s[tmp].isspace():
                tmp -= 1
            if tmp >= 0 and s[tmp] == ".":
                i = tmp - 1
                while i >= 0 and s[i].isspace():
                    i -= 1
                continue
            break
        else:
            break

    start = i + 1
    while start < arrow_pos and s[start].isspace():
        start += 1
    return start


def depth_violation(text):
    """Whether the access-depth checker would flag this text.

    Kept next to the fixer so a rewrite never trades an arrow finding for a
    depth finding. The regexes are defined below with the checker; Python
    resolves them at call time.
    """
    return bool(RE_POINTER_CHAIN.search(text) or RE_DOT_CHAIN.search(text)
                or RE_DEREF_CHAIN.search(text))


def replace_line_arrows(line):
    """Transform every mechanically safe 'expr->field' into '(*expr).field'.

    A rewrite is skipped when it would make the access-depth checker flag a
    line it did not flag before (for example `(*e).property->w` becoming
    `(*(*e).property).w`). Those need a hoisted local, not another dereference,
    so the arrow stays for manual work instead of trading one violation for
    another.
    """
    comment_pos = -1
    in_str = False
    for idx in range(len(line)):
        if line[idx] == '"' and (idx == 0 or line[idx - 1] != "\\"):
            in_str = not in_str
        elif not in_str and idx + 1 < len(line) and line[idx:idx + 2] == "//":
            comment_pos = idx
            break

    code_part = line[:comment_pos] if comment_pos != -1 else line
    comment_part = line[comment_pos:] if comment_pos != -1 else ""

    s = code_part
    search_from = 0
    while True:
        pos = s.find("->", search_from)
        if pos == -1:
            break
        rhs_match = re.match(r"^->\s*([A-Za-z_]\w*)", s[pos:])
        if not rhs_match:
            break
        rhs = rhs_match.group(1)
        rhs_len = len(rhs_match.group(0))
        lhs_start = find_lhs_backwards(s, pos)
        lhs = s[lhs_start:pos].strip()
        repl = f"(*{lhs}).{rhs}"
        candidate = s[:lhs_start] + repl + s[pos + rhs_len:]
        if depth_violation(candidate) and not depth_violation(s):
            search_from = pos + 2
            continue
        s = candidate
        search_from = lhs_start + len(repl)

    return s + comment_part


C_TYPES = (
    r"(?:fn|void|char|utf8|short|int|long|f32|d64|u8|u16|u32|u64|"
    r"||i32|int64_t|bytes|pointer|intptr_t|bool|unsigned|signed|"
    r"unsigned\s+char|unsigned\s+short|unsigned\s+int|unsigned\s+long|"
    r"struct\s+[A-Za-z_]\w*|const\s+[A-Za-z_]\w*|[A-Za-z_]\w*)"
)

RE_CAST_SPACE_INSIDE = re.compile(rf"\(\s*({C_TYPES})\s+(\*+)\s*\)")
RE_CAST_NO_SPACE_AFTER = re.compile(rf"\(\s*({C_TYPES}\*+)\)([\w\(])")
RE_NULL = re.compile(r"\bNULL\b")

# Primitive Spelling Law: `fn` is `void` in return position, and a read-only
# untyped pointer is `const_any`, `const any` qualifies the pointer, and the
# language discards that qualifier on a parameter.
#
# The `void` in these patterns is the C keyword the rule hunts for. It is not a
# spelling of the type in ecosystem source, and a mechanical `void`->`fn` sweep
# must not rewrite it: doing so turns each rule into a detector of the thing it
# is supposed to recommend.
RE_VOID_RETURN = re.compile(
    r"^\s*(?:(?:static|inline|extern|_Noreturn)\s+)*void\s+[A-Za-z_]\w*\s*\(")
RE_CONST_ANY = re.compile(r"\bconst\s+any\b")

# `void` is the C keyword, and after the `fn` rename it survives in ecosystem
# source only as the alias header's own definition and as data inside string
# literals (keyword tables, C snippets in tests, generated C). Comments and
# strings are stripped before this runs, so a hit here is a type spelling.
RE_VOID_KEYWORD = re.compile(r"\bvoid\b")
VOID_ALIAS_OWNER = "lib/lang/primitive.h"

# Empty parameter lists are `()`. `(fn)` names `void` through the typedef and is
# the same noise as `(void)`; `fn` keeps its one other job, the discard, where
# `(fn)` is followed by an expression rather than `;`, `,`, `)` or `{`.
# A parenthesized `fn` that follows a control keyword is a test of a
# function-pointer local (`if (fn)`, `while (fn)`), not a parameter list.
RE_EMPTY_PARAMS = re.compile(r"\(\s*fn\s*\)(?=\s*[;{),])")
RE_EMPTY_PARAMS_CONTROL = re.compile(r"(?:\bif|\bwhile|\bswitch|\bfor|\breturn)\s*$")


def is_control_paren(code, at):
    """True when the `(` at `at` belongs to a control keyword, not a declarator."""
    return bool(RE_EMPTY_PARAMS_CONTROL.search(code[:at]))

# `void**` is `any*`, and so is `fn**`, `fn` is `void` through the typedef, so
# both spellings name an untyped pointer. The depth lives in the stars.
RE_VOID_POINTER = re.compile(r"\b(?:void|fn)\s*\*")
RE_DOT_CHAIN = re.compile(r"\b[A-Za-z_]\w*(?:\.[A-Za-z_]\w*){3,}\b")
RE_DEREF_CHAIN = re.compile(
    r"\(\*[^()\n]+\)\.[A-Za-z_]\w*(?:\.[A-Za-z_]\w*)+")
RE_POINTER_CHAIN = re.compile(r"\(\*\(\*[A-Za-z_]\w*\)\.[A-Za-z_]\w*\)\.[A-Za-z_]\w*")

# --- Relational Memory Law: the allocation site rule ----------------------
# Memory_alloc is the engine's general allocator. It is confined to the roles
# that own objects (core, plus the allocator itself in re) and, inside them, to
# constructors: a function that builds one instance and hands it back. Any
# other use is an allocation with no owner, which is what this rule forbids.
MEMORY_ALLOC_TIERS = (
    "vex/re/",                 # lifetime: the allocator itself
    "vex/lifetime/",           # lifetime: host substrate
    "vex/vexspoke/",           # core
    "vex/determinant/",        # core
    "vex/graphvex/api/",       # core
    "vex/graphvex/darling/",   # core
    "vex/language/",           # core
    "vex/parse/",              # core
    "vex/samplerate/",         # core
    "vex/harness/",            # core
    "vex/sesh/",               # core
    "vex/darkbase/",           # core / app
    "vex/job/",                # tool (not alloc-exempt)
)
RE_MEMORY_ALLOC = re.compile(r"\bMemory_alloc\s*\(")
RE_FUNCTION_DEF = re.compile(
    r"^\s*(?:static\s+|inline\s+|const\s+|extern\s+|_Noreturn\s+|private\s+|public\s+|internal\s+|readonly\s+|final\s+)*"
    r"[A-Za-z_][A-Za-z0-9_]*[\s\*]+([A-Za-z_][A-Za-z0-9_]*)\s*\(")
RE_ACCESSOR_DEF = re.compile(
    r"^\s*(?:(?:static|inline|const|volatile|extern|_Noreturn|private|public|internal|readonly|final|struct|enum|union|unsigned|signed)\s+)*"
    r"[A-Za-z_][A-Za-z0-9_]*[\s\*]+([A-Za-z_][A-Za-z0-9_]*)\s*\(")
RE_DEREF_FIELD = re.compile(r"\(\*[^()\n]+\)\.\s*([A-Za-z_]\w*)")
RE_FIELD_WRITE_AFTER = re.compile(
    r"^(?:\s*\[[^\]]*\])*\s*(?:=(?!=)|[+\-*/%&|^]=|<<=|>>=|\+\+|--)")
RE_FIELD_WRITE_BEFORE = re.compile(r"(?:\+\+|--)\s*$")
RE_SETTER_NAME = re.compile(r"^[A-Z]\w*_set([A-Z]\w*)$")
RE_GETTER_NAME = re.compile(r"^[A-Z]\w*_([a-z]\w*)$")
CONTROL_WORDS = {"if", "for", "while", "switch", "return", "sizeof", "do", "else"}


def is_getter_accessor(fn_name, role, field):
    """True when the enclosing function is a ;;GETTER or Class_field getter."""
    if role == "GETTER":
        return not (fn_name and RE_SETTER_NAME.match(fn_name))
    if not fn_name:
        return False
    m = RE_GETTER_NAME.match(fn_name)
    if not m:
        return False
    prop = m.group(1)
    if re.match(r"^(?:get|set)[A-Z]", prop):
        return False
    return prop == field or prop == field + "Mut"


def is_setter_accessor(fn_name, role, field):
    """True when the enclosing function is a ;;SETTER Class_setField setter."""
    if not fn_name:
        return False
    if role == "SETTER":
        return True
    m = RE_SETTER_NAME.match(fn_name)
    if not m:
        return False
    prop = m.group(1)
    camel = prop[0].lower() + prop[1:]
    return camel == field or prop.lower() == field.lower()


# The only constructor is the one the Object() macro dispatches to: Class_N.
# A bare init() (or Class_init) is the one other entry point, for a final,
# non-constructable class. There is no third spelling.
CONSTRUCTOR_NAME = re.compile(r"[A-Z]\w*_[0-9]+")
FINAL_MARKER = ";;FINAL"
# Releasing memory is a documented act. It may happen in main, in a class's
# own teardown, or in a function the author marked ;;DECONSTRUCT. A behavior
# method may not free: whichever object owns the block releases it once, where
# the release is visible.
DECONSTRUCT_MARKER = ";;DECONSTRUCT"
RE_MEMORY_FREE = re.compile(r"\bMemory_free\s*\(")
RELEASE_SUFFIXES = ("_free", "_destroy", "_release", "_freeAll", "_destroyAll",
                    "_deconstruct")


# --- String Law: libc comparison and search -------------------------------
# strcmp/strncmp/strstr/strchr scan to a terminator that length-delimited text
# does not have, so they read past JSON views, mapped slices and bounded
# buffers. CharSequence owns the bounded implementations; no other file calls the
# libc forms.
RE_LIBC_STRING = re.compile(r"\b(strcmp|strncmp|strstr|strchr|strcpy|strcat)\s*\(")
RE_LIBC_PRINT = re.compile(r"\b(printf|fprintf|vprintf|vfprintf|sprintf|vsprintf)\s*\(")
RE_CHAR_KEYWORD = re.compile(r"\bchar\b")
RE_READONLY_UTF8_PTR = re.compile(r"\b(?:const\s+utf8|utf8\s+const)\s*\*")
RE_CHAR_SEQUENCE = re.compile(r"\bCharSequence\b|char_sequence\.h")
CHAR_KEYWORD_OWNERS = (
    "lib/lang/primitive.h",
    "lib/debug/print.h",
)
UTF8_SPELLING_OWNERS = (
    "lib/lang/primitive.h",
)
PRINT_OWNERS = (
    "lib/debug/print.c",
    "lib/debug/throw.h",
)
RE_TYPEDEF_STRUCT = re.compile(r"\btypedef\s+struct\b")
RE_STRUCT_DECL = re.compile(r"^\s*(?:(?:typedef\s+)?(?:struct|union|enum)\b|CLASS\s*\(\s*[A-Za-z_]\w*\s*\)\s*(?:\{|$))")
RE_CLASS_DEFINITION = re.compile(r"^\s*CLASS\s*\(\s*[A-Za-z_]\w*\s*\)\s*(?:\{|;|$)")
RE_RESOLVE_BYPASS = re.compile(r"\b((?:[A-Z]\w*|[a-z]\w*)_resolve)\s*\(")
RESOLVE_DOMAIN_ALLOWLIST = {
    "UpdateStore_resolve",
    "Hit_resolve",
    "SecureMemoryArena_resolve",
}
RE_INTENTIONAL_COMMENT = re.compile(r"\bINTENTIONAL\s*\(")
RE_CREATE_CONSTRUCTOR = re.compile(r"\b([A-Z]\w*_create[A-Za-z0-9_]*)\s*\(")
CREATE_ACTION_ALLOWLIST = {
    "Util_createDirectory",
    "Window_createPresentSurface",
}
RE_STRUCT_LITERAL = re.compile(r"\b[A-Z][A-Za-z0-9_]*\s+[A-Za-z_]\w*\s*=\s*\{\s*\.")
LIB_STRING_OWNERS = (
    "vex/re/primitive/vex-string.c",
)


def is_release_site(name):
    """main, a class teardown, or a constructor cleaning up its own failure."""
    return (name == "main" or name.startswith("free")
            or name.endswith(RELEASE_SUFFIXES) or is_constructor(name))
# The allocator implementation is the one place that may allocate freely: it
# is what Memory_alloc is, not a caller of it.
MEMORY_ALLOC_OWNERS = (
    "vex/re/nio/mem.c",
    "vex/re/nio/pool.c",
    "vex/re/nio/arena.c",
    "vex/re/nio/transient.c",
    "vex/re/struct/",
    "vex/re/substrate/",
    "vex/re/type/",
)


def is_alloc_owner(rel):
    """True for the RE allocator and its internal substrate/struct containers."""
    return rel in MEMORY_ALLOC_OWNERS or rel.startswith(MEMORY_ALLOC_OWNERS[4:])


def is_constructor(name):
    """Class_N (what Object() dispatches to) or init(): the only allocators."""
    return (bool(CONSTRUCTOR_NAME.fullmatch(name)) or name == "init"
            or re.search(r"_init(?:[A-Z0-9_]|$)", name) is not None)



def fix_cast_spacing(line):
    """Auto-fix cast spacing: (T *) -> (T*) and (T*)var -> (T*) var."""
    line = RE_CAST_SPACE_INSIDE.sub(r"(\1\2)", line)
    line = RE_CAST_NO_SPACE_AFTER.sub(r"(\1) \2", line)
    return line


def is_test_path(rel):
    return ("/tests/" in f"/{rel}/" or rel.startswith("tests/")
            or rel.rsplit("/", 1)[-1].endswith("_test.c")
            or rel.rsplit("/", 1)[-1].endswith("_test.m"))


class Linter:
    def __init__(self, root_paths, cwd=None):
        self.root_paths = list(root_paths)
        self.cwd = os.path.abspath(cwd or os.getcwd())
        self.files_scanned = 0
        self.files_would_fix = 0
        self.text_scanned = 0
        # `--fix --rule X` must rewrite only X. Without this, the filter ran
        # after the files were already written, so asking to fix one rule
        # rewrote every fixable rule in the tree.
        self._fix_filter = None

    def fix_enabled(self, rule):
        """True when a fix may be written for this rule."""
        return self._fix_filter is None or self._fix_filter in rule.lower()

    def rel(self, path):
        try:
            r = os.path.relpath(path, self.cwd).replace(os.sep, "/").replace("\\", "/")
            if r.startswith("worktree/"):
                r = r[len("worktree/"):]
            return r
        except ValueError:
            return str(path).replace(os.sep, "/").replace("\\", "/")

    def violation(self, rule, path, line, snippet, msg, fixable=False):
        return {
            "rule": rule,
            "file": path,
            "line": line,
            "snippet": snippet.strip(),
            "msg": msg,
            "fixable": fixable,
        }

    def check_layer_inversion(self, rel, line, lno):
        """Enforce the Vertical Integration Law: downward-only dependencies."""
        m = re.match(r'^\s*#include\s*["<]([^">]+)[">]', line)
        if not m:
            return None
        inc = m.group(1)

        roles = (
            ("lib/",
             ["lifetime/", "re/", "nio/", "vexspoke/", "darling/", "hotcwap/",
              "hot/", "api/", "determinant/", "samplerate/", "language/", "parse/",
              "sesh/", "harness/", "darkbase/", "primeagen/", "semicolon/"],
             "lifetime (floor)"),
            ("vex/lifetime/",
             ["darling/", "api/", "hot/", "hotcwap/", "determinant/",
              "samplerate/", "language/", "parse/", "sesh/", "harness/", "darkbase/",
              "primeagen/", "semicolon/"],
             "lifetime (substrate)"),
            ("vex/re/",
             ["vexspoke/", "oop/", "util/", "darling/", "hotcwap/", "window/",
              "hot/", "api/", "determinant/", "samplerate/", "language/", "parse/",
              "sesh/", "harness/", "darkbase/", "primeagen/", "semicolon/"],
             "lifetime (allocator/storage)"),
            ("vex/vexspoke/",
             ["darling/", "hotcwap/", "window/", "hot/", "api/",
              "vulkan/vk_iosurface.h", "vulkan/vk_scene.h",
              "vulkan/vk_view.h", "vulkan/sdf_gpu.h", "primeagen/", "semicolon/"],
             "core (compute)"),
            ("vex/graphvex/darling/",
             ["api/", "primeagen/", "semicolon/"],
             "core (UI)"),
            ("vex/graphvex/api/",
             ["darling/", "hotcwap/", "hot/", "primeagen/", "semicolon/"],
             "core (GPU driver)"),
        )
        for prefix, prohibited, label in roles:
            if not rel.startswith(prefix):
                continue
            for p in prohibited:
                if inc.startswith(p) and not (is_test_path(rel) and inc.startswith("darling/test/")):
                    return self.violation(
                        "Vertical Integration Law (Layer Inversion)",
                        rel, lno, line,
                        f"{label} includes downstream header '{inc}'")
        return None

    def scan_file(self, path, fix=False, dry_run=False):
        rel = self.rel(path)
        violations = []
        has_overview = False
        has_definition = False
        new_lines = []
        modified = False

        try:
            with open(path, "r", encoding="utf-8", errors="replace") as f:
                lines = f.readlines()
        except OSError as exc:
            return [self.violation("Read error", rel, 0, "", str(exc))]

        is_final = any(FINAL_MARKER in line for line in lines[:150])
        is_deconstruct = any(DECONSTRUCT_MARKER in line for line in lines[:150])
        in_multiline = False
        function = ""
        function_floor = 0
        pending = ""
        in_struct = False
        struct_floor = 0
        pending_struct = False
        accessor_fn = ""
        accessor_floor = 0
        pending_accessor = ""
        accessor_role = ""
        pending_role = ""
        depth = 0
        in_macro = False
        for lno, raw_line in enumerate(lines, 1):
            state_before = in_multiline
            code, in_multiline = strip_comments_and_strings(raw_line, in_multiline)
            is_macro_line = in_macro or raw_line.lstrip().startswith("#")
            in_macro = is_macro_line and raw_line.rstrip().endswith("\\")

            if function and has_comment_outside_strings(raw_line, state_before):
                violations.append(self.violation(
                    "Comment & Documentation Placement Law (In-body comment)",
                    rel, lno, raw_line,
                    "No comments inside function bodies; place docs or ;;INTENTION(\"...\") before the function"))

            if in_struct and has_comment_outside_strings(raw_line, state_before):
                if "}" in code and depth + code.count("{") - code.count("}") <= struct_floor:
                    before_close = raw_line.split("}", 1)[0]
                    if has_comment_outside_strings(before_close, state_before):
                        violations.append(self.violation(
                            "Comment & Documentation Placement Law (Struct-body comment)",
                            rel, lno, raw_line,
                            "No comments inside struct bodies; document fields in /** ... */ above the struct"))
                else:
                    violations.append(self.violation(
                        "Comment & Documentation Placement Law (Struct-body comment)",
                        rel, lno, raw_line,
                        "No comments inside struct bodies; document fields in /** ... */ above the struct"))

            if find_line_comment(raw_line, state_before) != -1:
                violations.append(self.violation(
                    "Comment & Documentation Placement Law (No // comments)",
                    rel, lno, raw_line,
                    "Line comments ('//') are banned; use ;;INTENTION(\"...\") for intent or /** ... */ doc blocks above declarations"))

            if (has_comment_outside_strings(raw_line, state_before)
                    and RE_INTENTIONAL_COMMENT.search(raw_line)
                    and not RE_INTENTIONAL_COMMENT.search(code)):
                violations.append(self.violation(
                    "Comment & Documentation Placement Law (Use ;;INTENTION)",
                    rel, lno, raw_line,
                    "Use compile-time ;;INTENTION(\"...\") above declarations instead of comment-only INTENTIONAL(...)"))

            if ";;GETTER" in code:
                pending_role = "GETTER"
            elif ";;SETTER" in code:
                pending_role = "SETTER"
            elif ";;CONSTRUCTOR" in code:
                pending_role = "CONSTRUCTOR"
            elif ";;DECONSTRUCT" in code:
                pending_role = "DECONSTRUCT"

            definition = RE_FUNCTION_DEF.match(code)
            if definition and not function and definition.group(1) not in CONTROL_WORDS:
                pending = definition.group(1)
            active = function or pending

            acc_def = RE_ACCESSOR_DEF.match(code)
            if acc_def and not accessor_fn and acc_def.group(1) not in CONTROL_WORDS:
                pending_accessor = acc_def.group(1)
            active_accessor = accessor_fn or pending_accessor
            active_role = accessor_role or pending_role

            # A prototype names Memory_alloc but calls nothing: skip it.
            declaration = (
                definition is not None and definition.group(1) == "Memory_alloc"
            )
            if (RE_MEMORY_ALLOC.search(code) and not declaration
                    and not is_test_path(rel)
                    and not is_alloc_owner(rel)):
                if not rel.startswith(MEMORY_ALLOC_TIERS):
                    violations.append(self.violation(
                        "Relational Memory Law (Allocation site)", rel, lno,
                        raw_line,
                        f"Memory_alloc is confined to core roles "
                        f"(found in '{active or 'file scope'}')"))
                elif (not is_final and not is_constructor(active)
                        and active_role != "CONSTRUCTOR"):
                    violations.append(self.violation(
                        "Relational Memory Law (Allocation site)", rel, lno,
                        raw_line,
                        f"Memory_alloc outside the Object() constructor or "
                        f"init() (found in '{active or 'file scope'}')"))

            if (RE_MEMORY_FREE.search(code) and not is_test_path(rel)
                    and not is_alloc_owner(rel) and not is_deconstruct
                    and active_role != "DECONSTRUCT"
                    and not is_release_site(active)):
                violations.append(self.violation(
                    "Relational Memory Law (Release site)", rel, lno, raw_line,
                    f"Memory_free outside main, a teardown, or ;;DECONSTRUCT "
                    f"(found in '{active or 'file scope'}')"))

            libc_string = RE_LIBC_STRING.search(code)
            if libc_string and rel not in LIB_STRING_OWNERS:
                violations.append(self.violation(
                    "String Law (libc string call)", rel, lno, raw_line,
                    f"'{libc_string.group(1)}' is unbounded; use string_compare, "
                    f"string_equals, string_indexOf, or string_findChar"))

            libc_print = RE_LIBC_PRINT.search(code)
            if libc_print and rel not in PRINT_OWNERS:
                violations.append(self.violation(
                    "Console Law (libc print call)", rel, lno, raw_line,
                    f"'{libc_print.group(1)}' is banned; use print(...), fprint(stderr, ...), "
                    f"Print_concatArgs, or snprintf"))

            if RE_CHAR_KEYWORD.search(code) and rel not in CHAR_KEYWORD_OWNERS:
                violations.append(self.violation(
                    "String Law (char keyword)", rel, lno, raw_line,
                    "'char' is banned outside lib/lang/primitive.h; use 'utf8', 'string', 'variable', or 'varchar'"))

            if rel not in UTF8_SPELLING_OWNERS and RE_READONLY_UTF8_PTR.search(code):
                violations.append(self.violation(
                    "String Law (read-only text spelling)", rel, lno, raw_line,
                    "Read-only text is spelled 'string', never 'const utf8 *'"))

            if RE_CHAR_SEQUENCE.search(code) or "char_sequence.h" in raw_line:
                violations.append(self.violation(
                    "String Law (no CharSequence)", rel, lno, raw_line,
                    "CharSequence is removed; use string (string_*), variable, or varchar"))

            comment_text = extract_comments_outside_strings(raw_line, state_before)
            if comment_text:
                if "->" in comment_text:
                    violations.append(self.violation(
                        "Comment & Documentation Placement Law (Arrow in comment)",
                        rel, lno, raw_line,
                        "Never use '->' in comments or docstrings; use 'to' or 'owns'/'borrows' with cardinality"))
                if RE_NULL.search(comment_text):
                    violations.append(self.violation(
                        "Primitive Spelling Law (NULL in comment)",
                        rel, lno, raw_line,
                        "'NULL' in comments/docstrings is not C23; use 'nullptr'"))

            if lno <= 150:
                if ";;OVERVIEW" in raw_line:
                    has_overview = True
                if ";;DEFINITION" in raw_line:
                    has_definition = True

            if (path.endswith((".c", ".m")) and not is_test_path(rel)
                    and raw_line.strip() in (";;DEFINITION", ";;OVERVIEW")):
                next_nonblank = ""
                for probe in lines[lno:]:
                    if probe.strip():
                        next_nonblank = probe.strip()
                        break
                if not next_nonblank.startswith("/*"):
                    violations.append(self.violation(
                        "Living Documentation Law (Empty marker)", rel, lno,
                        raw_line,
                        f"Populate '{raw_line.strip()}' with a /** ... */ doc block reflecting this file/struct"))

            if has_non_ascii_dash_outside_strings(raw_line):
                violations.append(self.violation(
                    "No Non-ASCII Dash Law", rel, lno, raw_line,
                    "Em-dash/en-dash is forbidden; use '--'", fixable=True))
                if fix and self.fix_enabled("No Non-ASCII Dash Law"):
                    fixed = replace_non_ascii_dashes_outside_strings(raw_line)
                    if fixed != raw_line:
                        raw_line, modified = fixed, True

            if not is_macro_line:
                if is_one_liner_function(code, depth):
                    expanded_fn = expand_one_liner_function(raw_line)
                    violations.append(self.violation(
                        "Semantic Consistency Law (One-liner function)", rel, lno,
                        raw_line,
                        "Never write one-liner function bodies (including getters and setters); expand across multiple lines",
                        fixable=expanded_fn is not None))
                    if fix and self.fix_enabled("Semantic Consistency Law (One-liner function)") and expanded_fn is not None:
                        raw_line, modified = expanded_fn, True
                elif is_one_liner_conditional(code, depth):
                    expanded_cond = expand_one_liner_conditional(raw_line)
                    violations.append(self.violation(
                        "Semantic Consistency Law (One-liner conditional)", rel, lno,
                        raw_line,
                        "Single-statement conditionals are still conditionals; put the body on the next indented line",
                        fixable=expanded_cond is not None))
                    if fix and self.fix_enabled("Semantic Consistency Law (One-liner conditional)") and expanded_cond is not None:
                        raw_line, modified = expanded_cond, True
                if path.endswith((".c", ".m", ".mm")) and RE_TYPEDEF_STRUCT.search(code):
                    violations.append(self.violation(
                        "Header Ownership Law (typedef struct in source)", rel, lno,
                        raw_line,
                        "Place 'typedef struct' definitions in headers (dir/dir.h), never in .c/.m source files"))
                if path.endswith((".c", ".m", ".mm")) and RE_CLASS_DEFINITION.match(code):
                    violations.append(self.violation(
                        "Header Ownership Law (CLASS in source)", rel, lno,
                        raw_line,
                        "Place CLASS(Name) definitions in headers (dir/dir.h or *_internal.h), never in .c/.m/.mm source files"))
                m_resolve = RE_RESOLVE_BYPASS.search(code)
                if m_resolve and m_resolve.group(1) not in RESOLVE_DOMAIN_ALLOWLIST:
                    violations.append(self.violation(
                        "Semantic Consistency Law (Resolve bypass helper)", rel, lno,
                        raw_line,
                        "Never write or call *_resolve bypass helpers; read 'NameData *x = self.pointer;' directly inside ;;GETTER/;;SETTER"))
                m_create = RE_CREATE_CONSTRUCTOR.search(code)
                if m_create and m_create.group(1) not in CREATE_ACTION_ALLOWLIST:
                    violations.append(self.violation(
                        "Constructor Law (_create constructor)", rel, lno,
                        raw_line,
                        f"Public constructors use Class(...) overload macros or clean named constructors, not '{m_create.group(1)}(...)'"))
                if RE_STRUCT_LITERAL.search(code):
                    violations.append(self.violation(
                        "Constructor Law (Struct-literal construction)", rel, lno,
                        raw_line,
                        "Never construct objects with 'Class var = { .field = ... }'; use Class(...), Class_add(...), or Class_zero"))

            layer = self.check_layer_inversion(rel, raw_line, lno)
            if layer:
                violations.append(layer)

            if re.match(r'^\s*#include\s*["<]\.\./', raw_line):
                violations.append(self.violation(
                    "Canonical Include Paths Law", rel, lno, raw_line,
                    "Prohibited '../' parent directory traversal in include path",
                    fixable=True))
                if fix and self.fix_enabled("Canonical Include Paths Law"):
                    fixed = re.sub(r'#include\s*"\.\./src/([^"]+)"',
                                   r'#include "\1"', raw_line)
                    if fixed != raw_line:
                        raw_line, modified = fixed, True

            if "->" in code and re.search(r"->\s*[A-Za-z_]\w*", code):
                fixed_line = replace_line_arrows(raw_line)
                violations.append(self.violation(
                    "Semantic Consistency Law (Reference form)", rel, lno,
                    raw_line, "Found arrow operator '->'. Use '(*ptr).field'.",
                    fixable=fixed_line != raw_line))
                if fix and self.fix_enabled("Semantic Consistency Law (Reference form)") and fixed_line != raw_line:
                    raw_line, modified = fixed_line, True

            m_space_inside = RE_CAST_SPACE_INSIDE.search(code)
            if m_space_inside:
                violations.append(self.violation(
                    "Semantic Consistency Law (Cast and pointer spelling)",
                    rel, lno, raw_line,
                    f"Space before '*' inside cast paren: '{m_space_inside.group(0)}'",
                    fixable=True))
                if fix and self.fix_enabled("Semantic Consistency Law (Cast and pointer spelling)"):
                    fixed = fix_cast_spacing(raw_line)
                    if fixed != raw_line:
                        raw_line, modified = fixed, True

            m_no_space = RE_CAST_NO_SPACE_AFTER.search(code)
            if m_no_space:
                violations.append(self.violation(
                    "Semantic Consistency Law (Cast and pointer spelling)",
                    rel, lno, raw_line,
                    f"Missing space after cast paren: '{m_no_space.group(0)}'",
                    fixable=True))
                if fix and self.fix_enabled("Semantic Consistency Law (Cast and pointer spelling)"):
                    fixed = fix_cast_spacing(raw_line)
                    if fixed != raw_line:
                        raw_line, modified = fixed, True

            if RE_NULL.search(code):
                violations.append(self.violation(
                    "Semantic Consistency Law (Cast and pointer spelling)",
                    rel, lno, raw_line,
                    "'NULL' is not C23; use 'nullptr'", fixable=True))
                if fix and self.fix_enabled("Semantic Consistency Law (Cast and pointer spelling)"):
                    fixed, _ = rewrite_code(
                        raw_line, state_before,
                        lambda s: RE_NULL.sub("nullptr", s))
                    if fixed != raw_line:
                        raw_line, modified = fixed, True

            if RE_VOID_RETURN.match(code):
                fixed_line = RE_VOID_RETURN.sub(
                    lambda m: m.group(0).replace("void", "fn", 1), raw_line, count=1)
                violations.append(self.violation(
                    "Primitive Spelling Law (fn return)", rel, lno, raw_line,
                    "Function returning no value is spelled 'fn', not 'void'",
                    fixable=fixed_line != raw_line))
                if fix and self.fix_enabled("Primitive Spelling Law (fn return)") and fixed_line != raw_line:
                    raw_line, modified = fixed_line, True

            if RE_CONST_ANY.search(code):
                fixed_line = RE_CONST_ANY.sub("const_any", raw_line)
                violations.append(self.violation(
                    "Primitive Spelling Law (const_any)", rel, lno, raw_line,
                    "'const any' is a const pointer; read-only untyped data is 'const_any'",
                    fixable=True))
                if fix and self.fix_enabled("Primitive Spelling Law (const_any)") and fixed_line != raw_line:
                    raw_line, modified = fixed_line, True

            # Not auto-fixed on purpose: `void *` becomes `any`, so `void **`
            # becomes `any *`, a rewrite that consumes a star. Replacing the
            # token instead would turn `void**` into `any**` and silently add a
            # level of indirection.
            if RE_VOID_POINTER.search(code) and rel != VOID_ALIAS_OWNER:
                violations.append(self.violation(
                    "Primitive Spelling Law (void pointer)", rel, lno, raw_line,
                    "'void*' and 'fn*' are spelled 'any', and 'void**' is 'any*': the depth lives in the stars"))

            if RE_VOID_KEYWORD.search(code) and rel != VOID_ALIAS_OWNER:
                violations.append(self.violation(
                    "Primitive Spelling Law (void keyword)", rel, lno, raw_line,
                    "'void' is spelled 'fn' in return position and 'any' as a pointer; the alias header is the one place it is defined"))

            empty = RE_EMPTY_PARAMS.search(code)
            if empty and not is_control_paren(code, empty.start()):
                fixed_line, _ = rewrite_code(
                    raw_line, state_before,
                    lambda s: RE_EMPTY_PARAMS.sub("()", s))
                violations.append(self.violation(
                    "Primitive Spelling Law (empty params)", rel, lno, raw_line,
                    "Empty parameter lists are '()'; '(fn)' is the same noise as '(void)'",
                    fixable=fixed_line != raw_line))
                if fix and self.fix_enabled("Primitive Spelling Law (empty params)") and fixed_line != raw_line:
                    raw_line, modified = fixed_line, True

            chain = self.check_two_layer_cap(rel, code, lno, raw_line)
            if chain:
                violations.append(chain)

            violations.extend(self.check_field_accessor(
                rel, code, lno, raw_line, active_accessor, active_role))

            opens = code.count("{")
            closes = code.count("}")
            if (not function and not in_struct and not is_macro_line
                    and RE_STRUCT_DECL.match(code) and definition is None):
                before_brace = code.split("{", 1)[0]
                if ";" not in before_brace:
                    pending_struct = True
            if not in_struct and pending_struct and opens > 0:
                in_struct = True
                struct_floor = depth
                pending_struct = False
                brace_idx = raw_line.find("{")
                if brace_idx != -1:
                    inner_slice = raw_line[brace_idx + 1:]
                    if depth + opens - closes <= struct_floor and "}" in inner_slice:
                        inner_slice = inner_slice.rsplit("}", 1)[0]
                    if has_comment_outside_strings(inner_slice, state_before):
                        violations.append(self.violation(
                            "Comment & Documentation Placement Law (Struct-body comment)",
                            rel, lno, raw_line,
                            "No comments inside struct bodies; document fields in /** ... */ above the struct"))
            if not function and pending and opens > 0:
                function = pending
                function_floor = depth
                pending = ""
            if not accessor_fn and pending_accessor and opens > 0:
                accessor_fn = pending_accessor
                accessor_role = pending_role
                accessor_floor = depth
                pending_accessor = ""
                pending_role = ""
            depth += opens - closes
            if function and depth <= function_floor:
                function = ""
            if in_struct and depth <= struct_floor:
                in_struct = False
            if pending_struct and ";" in code and opens == 0:
                pending_struct = False
            if accessor_fn and depth <= accessor_floor:
                accessor_fn = ""
                accessor_role = ""
            if (";" in code and ";;GETTER" not in code and ";;SETTER" not in code
                    and ";;CONSTRUCTOR" not in code and ";;DECONSTRUCT" not in code
                    and not accessor_fn and opens == 0):
                pending_accessor = ""
                pending_role = ""

            new_lines.append(raw_line)

        if path.endswith((".c", ".m")) and not is_test_path(rel):
            if not has_overview:
                violations.append(self.violation(
                    "Living Documentation Law", rel, 1, rel,
                    "Missing ';;OVERVIEW' in the first 150 lines"))
            if not has_definition:
                violations.append(self.violation(
                    "Living Documentation Law", rel, 1, rel,
                    "Missing ';;DEFINITION' in the first 150 lines"))

        if fix and modified and dry_run:
            self.files_would_fix += 1

        if fix and modified and not dry_run:
            try:
                with open(path, "w", encoding="utf-8", newline="\n") as f:
                    f.writelines(new_lines)
            except OSError as exc:
                violations.append(self.violation(
                    "Write error", rel, 0, "", str(exc)))

        return violations

    def check_two_layer_cap(self, rel, code, lno, raw_line):
        """Enforce the Semantic Consistency Law (Access depth)."""
        if RE_POINTER_CHAIN.search(code):
            return self.violation(
                "Semantic Consistency Law (Access depth)", rel, lno, raw_line,
                "Expression traverses 3+ pointer layers; hoist a local.")
        if RE_DOT_CHAIN.search(code) or RE_DEREF_CHAIN.search(code):
            return self.violation(
                "Semantic Consistency Law (Access depth)", rel, lno, raw_line,
                "Member chain traverses 3+ layers; hoist a local.")
        return None

    def check_field_accessor(self, rel, code, lno, raw_line, active_fn, active_role):
        """Enforce the Semantic Consistency Law (Field accessor)."""
        found = []
        for m in RE_DEREF_FIELD.finditer(code):
            field = m.group(1)
            after = code[m.end():]
            before = code[:m.start()]
            is_write = bool(RE_FIELD_WRITE_AFTER.match(after)
                            or RE_FIELD_WRITE_BEFORE.search(before))
            cap_field = field[0].upper() + field[1:] if field else "Field"
            if is_write:
                if not is_setter_accessor(active_fn, active_role, field):
                    found.append(self.violation(
                        "Semantic Consistency Law (Field accessor)",
                        rel, lno, raw_line,
                        f"Direct '(*ptr).{field} = ...' write outside setter; "
                        f"use 'Class_set{cap_field}(ptr, params)'"))
            else:
                if not is_getter_accessor(active_fn, active_role, field):
                    found.append(self.violation(
                        "Semantic Consistency Law (Field accessor)",
                        rel, lno, raw_line,
                        f"Direct '(*ptr).{field}' read outside getter; "
                        f"use 'Class_{field}(ptr)'"))
        return found

    def scan_text(self):
        """No Section Sign Law: U+00A7 is forbidden in tracked text."""
        violations = []
        seen = set()
        for root in dict.fromkeys(self.root_paths + list(TEXT_ROOTS)):
            if not os.path.isabs(root):
                root = os.path.join(self.cwd, root)
            if not os.path.isdir(root):
                continue
            for dirpath, dirnames, filenames in os.walk(root):
                dirnames[:] = [d for d in dirnames if d not in EXCLUDE_DIRS]
                for fname in sorted(filenames):
                    if not fname.endswith(TEXT_SUFFIXES):
                        continue
                    path = os.path.join(dirpath, fname)
                    real = os.path.realpath(path)
                    if real in seen or fname in EXCLUDE_FILES:
                        continue
                    seen.add(real)
                    try:
                        if os.path.getsize(path) > 8 * 1024 * 1024:
                            continue
                        with open(path, "r", encoding="utf-8",
                                  errors="ignore") as f:
                            for lno, line in enumerate(f, 1):
                                if SECTION_SIGN in line:
                                    self.text_scanned += 1
                                    violations.append(self.violation(
                                        "No Section Sign Law", self.rel(path),
                                        lno, line,
                                        "U+00A7 is forbidden; write 'section'"))
                                    break
                    except OSError:
                        continue
        return violations

    def collect(self, fix=False, dry_run=False, filter_rule=None):
        violations = []
        self._fix_filter = filter_rule.lower() if filter_rule else None
        for root_path in self.root_paths:
            if not os.path.isabs(root_path):
                root_path = os.path.join(self.cwd, root_path)
            if os.path.isfile(root_path):
                fname = os.path.basename(root_path)
                if fname not in EXCLUDE_FILES and fname.endswith(SOURCE_SUFFIXES):
                    self.files_scanned += 1
                    violations.extend(self.scan_file(root_path, fix=fix, dry_run=dry_run))
                continue
            if not os.path.isdir(root_path):
                continue
            for dirpath, dirnames, filenames in os.walk(root_path):
                dirnames[:] = [d for d in dirnames if d not in EXCLUDE_DIRS]
                for fname in sorted(filenames):
                    if fname in EXCLUDE_FILES:
                        continue
                    if not fname.endswith(SOURCE_SUFFIXES):
                        continue
                    fpath = os.path.join(dirpath, fname)
                    self.files_scanned += 1
                    violations.extend(self.scan_file(fpath, fix=fix, dry_run=dry_run))

        violations.extend(self.scan_text())
        if filter_rule:
            needle = filter_rule.lower()
            violations = [v for v in violations if needle in v["rule"].lower()]
        return violations


def load_baseline(path):
    with open(path, "r", encoding="utf-8") as f:
        data = json.load(f)
    if not isinstance(data, dict) or data.get("version") != 1:
        raise ValueError(f"{path}: unsupported baseline format")
    return {str(k): int(v) for k, v in data.get("counts", {}).items()}


def save_baseline(path, violations):
    counts = Counter(f"{v['file']}::{v['rule']}" for v in violations)
    data = {
        "version": 1,
        "note": "Ratchet baseline: CI fails only when a file/rule count grows.",
        "total": len(violations),
        "counts": {k: counts[k] for k in sorted(counts)},
    }
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        json.dump(data, f, indent=2, sort_keys=False)
        f.write("\n")


def summarize(violations):
    rule_counts = Counter(v["rule"] for v in violations)
    repo_counts = Counter()
    for v in violations:
        parts = v["file"].split("/")
        repo_counts["/".join(parts[:3]) if parts[0] == "suite" else parts[0]] += 1
    return rule_counts, repo_counts


def ratchet_diff(violations, baseline):
    counts = Counter(f"{v['file']}::{v['rule']}" for v in violations)
    new = {k: counts[k] - baseline.get(k, 0)
           for k in counts if counts[k] > baseline.get(k, 0)}
    retired = {k: baseline[k] for k in baseline if counts.get(k, 0) < baseline[k]}
    return new, retired, sum(new.values()), sum(retired.values())


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="VexGraph style & architectural linter")
    parser.add_argument("--fix", action="store_true",
                        help="rewrite the mechanical subset (arrows, casts, NULL, spacing)")
    parser.add_argument("--dry-run", action="store_true",
                        help="with --fix: report what would be rewritten, write nothing")
    parser.add_argument("--verbose", "-v", action="store_true",
                        help="print every violation with its snippet")
    parser.add_argument("--rule", default=None, help="filter by rule title")
    parser.add_argument("--json", action="store_true",
                        help="machine-readable report on stdout")
    parser.add_argument("--baseline", default=None,
                        help="ratchet against a recorded baseline; fail only on new debt")
    parser.add_argument("--write-baseline", default=None,
                        help="record the current violations as the ratchet baseline")
    parser.add_argument("--no-color", action="store_true",
                        help="disable ANSI colors")
    parser.add_argument("paths", nargs="*", default=None,
                        help="roots to scan (defaults to the live workspace roots)")
    args = parser.parse_args(argv)

    if args.no_color:
        global RED, GREEN, YELLOW, CYAN, BOLD, RESET
        RED = GREEN = YELLOW = CYAN = BOLD = RESET = ""

    roots = args.paths or [p for p in DEFAULT_ROOTS if os.path.isdir(p)]
    if not roots:
        print("linter: no scannable roots; pass an explicit path", file=sys.stderr)
        return 2
    if args.baseline and args.write_baseline:
        print("linter: choose --baseline or --write-baseline, not both",
              file=sys.stderr)
        return 2

    linter = Linter(roots)
    if args.dry_run and not args.fix:
        print("linter: --dry-run only makes sense with --fix", file=sys.stderr)
        return 2
    violations = linter.collect(fix=args.fix, dry_run=args.dry_run, filter_rule=args.rule)
    rule_counts, repo_counts = summarize(violations)

    if args.write_baseline:
        save_baseline(args.write_baseline, violations)
        if not args.json:
            print(f"{BOLD}{CYAN}Recorded {len(violations)} violation(s) "
                  f"to {args.write_baseline}{RESET}")
        return 0

    baseline = load_baseline(args.baseline) if args.baseline else None
    new_counts, retired_counts, new_total, retired_total = (
        ratchet_diff(violations, baseline) if baseline is not None
        else ({}, {}, 0, 0))

    if args.json:
        report = {
            "files_scanned": linter.files_scanned,
            "files_would_fix": linter.files_would_fix,
            "total": len(violations),
            "by_rule": dict(rule_counts.most_common()),
            "by_repo": dict(repo_counts.most_common()),
            "violations": violations,
        }
        if baseline is not None:
            report["baseline"] = {
                "new": new_total,
                "retired": retired_total,
                "new_by_key": dict(sorted(new_counts.items())),
            }
        print(json.dumps(report, indent=2, sort_keys=False))
    else:
        print(f"{BOLD}{CYAN}=== VexGraph Architectural & Style Compliance ==={RESET}")
        mode = f"{YELLOW}[FIX]{RESET}" if args.fix else f"{CYAN}[AUDIT]{RESET}"
        print(f"Mode: {mode} | Roots: {', '.join(roots)}\n")

        if args.verbose:
            for v in violations:
                print(f"{RED}x {v['rule']}{RESET} at "
                      f"{BOLD}{v['file']}:{v['line']}{RESET}")
                print(f"  {v['snippet']}")
                print(f"  {CYAN}-> {v['msg']}{RESET}\n")

        print(f"Source files scanned: {BOLD}{linter.files_scanned}{RESET}")
        print(f"Files carrying U+00A7: {BOLD}{linter.text_scanned}{RESET}")
        color = GREEN if not violations else RED
        print(f"Total violations: {BOLD}{color}{len(violations)}{RESET}\n")

        if rule_counts:
            print(f"{BOLD}By rule:{RESET}")
            for rule, count in rule_counts.most_common():
                print(f"  {RED}x{RESET} {rule}: {BOLD}{count}{RESET}")
            print()
        if repo_counts:
            print(f"{BOLD}By repo:{RESET}")
            for repo, count in repo_counts.most_common(12):
                print(f"  {YELLOW}{count:6d}{RESET}  {repo}")
            print()

        if baseline is not None:
            color = GREEN if new_total == 0 else RED
            print(f"Ratchet: {BOLD}{color}{new_total} new{RESET}, "
                  f"{retired_total} retired, "
                  f"{sum(baseline.values())} recorded debt")
            for key, count in sorted(new_counts.items())[:20]:
                print(f"  {RED}+{count}{RESET} {key}")
            print()

        if not args.fix and not violations and baseline is None:
            print(f"{GREEN}No violations found.{RESET}")
        elif not args.fix:
            print(f"{YELLOW}Tip:{RESET} `--fix` rewrites the mechanical subset; "
                  f"`tools/arrange.py` handles layout.")

    if args.fix:
        return 0
    if baseline is not None:
        return 1 if new_total else 0
    return 1 if violations else 0


if __name__ == "__main__":
    sys.exit(main())
