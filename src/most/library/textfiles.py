"""Sections of text materials (TASKS item 3): Markdown by headings, plain text as one section, code per
function. A text material has no pages: page numbers are line numbers (1-based), so chunks, the reader
and tasks keep working with the same columns.

Python is split with `ast` (functions, classes, methods); JS/TS, Go and Rust by top-level declarations at
column 0; other languages stay one section per file. Module-level code between them becomes its own
section when it has at least MODULE_MIN_LINES non-blank lines.
"""
from __future__ import annotations

import ast
import re
from dataclasses import dataclass
from pathlib import Path

MARKDOWN = frozenset({".md", ".markdown"})
PLAIN = frozenset({".txt", ".text", ".rst"})
SPLIT_CODE = frozenset({".py", ".js", ".jsx", ".mjs", ".cjs", ".ts", ".tsx", ".go", ".rs"})
WHOLE_CODE = frozenset({".java", ".kt", ".swift", ".c", ".h", ".cc", ".cpp", ".hpp", ".cs", ".rb", ".php",
                        ".scala", ".r", ".jl", ".m", ".sql", ".sh", ".lua", ".hs", ".ml", ".ex", ".dart"})
MODULE_MIN_LINES = 3


@dataclass(frozen=True)
class Part:
    title: str
    level: int
    line_from: int
    line_to: int
    source: str  # text | headings | code
    path: tuple[str, ...] = ()  # titles of the headings above it (Markdown), for the embedding header


def text_kind(suffix: str) -> str | None:
    s = suffix.lower()
    if s in MARKDOWN:
        return "markdown"
    if s in PLAIN:
        return "text"
    if s in SPLIT_CODE or s in WHOLE_CODE:
        return "code"
    return None


def split_file(text: str, suffix: str, name: str) -> list[Part]:
    lines = text.splitlines() or [""]
    s = suffix.lower()
    if s in MARKDOWN:
        parts = _markdown(lines, Path(name).stem)
    elif s == ".py":
        parts = _python(text, lines, name)
    elif s in SPLIT_CODE:
        parts = _declarations(lines, name, _DECL[s])
    else:
        parts = []
    if not parts:  # plain text, other languages, nothing recognised
        title = Path(name).stem if text_kind(s) != "code" else name
        parts = [Part(title, 1, 1, len(lines), "text" if text_kind(s) != "code" else "code")]
    return parts


# ---------- Markdown ----------

_HEADING = re.compile(r"^(#{1,6})\s+(.+?)\s*#*\s*$")
_FENCE = re.compile(r"^\s*(```|~~~)")


def _markdown(lines: list[str], stem: str) -> list[Part]:
    heads: list[tuple[int, int, str]] = []
    fenced = False
    for i, line in enumerate(lines, 1):
        if _FENCE.match(line):
            fenced = not fenced
        elif not fenced and (m := _HEADING.match(line)):
            heads.append((i, len(m.group(1)), m.group(2).strip()))
    if not heads:
        return []
    parts = []
    if any(line.strip() for line in lines[: heads[0][0] - 1]):
        parts.append(Part(stem, 1, 1, heads[0][0] - 1, "text"))
    above: list[tuple[int, str]] = []
    for k, (line, level, title) in enumerate(heads):
        end = heads[k + 1][0] - 1 if k + 1 < len(heads) else len(lines)
        while above and above[-1][0] >= level:
            above.pop()
        parts.append(Part(title, level, line, end, "headings", tuple(t for _lvl, t in above)))
        above.append((level, title))
    return parts


# ---------- code ----------

def _python(text: str, lines: list[str], name: str) -> list[Part]:
    try:
        tree = ast.parse(text)
    except (SyntaxError, ValueError):
        return []
    parts: list[Part] = []

    def start(node) -> int:
        return min([node.lineno] + [d.lineno for d in getattr(node, "decorator_list", [])])

    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            parts.append(Part(f"{node.name}()", 1, start(node), node.end_lineno, "code"))
        elif isinstance(node, ast.ClassDef):
            methods = [n for n in node.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]
            head_end = start(methods[0]) - 1 if methods else node.end_lineno
            while head_end > start(node) and not lines[head_end - 1].strip():
                head_end -= 1
            parts.append(Part(f"class {node.name}", 1, start(node), head_end, "code"))
            parts += [Part(f"{node.name}.{m.name}()", 2, start(m), m.end_lineno, "code") for m in methods]
    return _with_module_code(parts, lines, name)


_JS = [(re.compile(r"^(?:export\s+)?(?:default\s+)?(?:async\s+)?function\*?\s+([A-Za-z_$][\w$]*)"), "{}()"),
       (re.compile(r"^(?:export\s+)?(?:const|let|var)\s+([A-Za-z_$][\w$]*)\s*(?::[^=]+)?=\s*(?:async\s+)?"
                   r"(?:\([^)]*\)|[A-Za-z_$][\w$]*)\s*(?::[^=]+)?=>"), "{}()"),
       (re.compile(r"^(?:export\s+)?(?:default\s+)?(?:abstract\s+)?class\s+([A-Za-z_$][\w$]*)"), "class {}")]
_DECL = {
    **{s: _JS for s in (".js", ".jsx", ".mjs", ".cjs", ".ts", ".tsx")},
    ".go": [(re.compile(r"^func\s+(?:\([^)]*\)\s*)?([A-Za-z_]\w*)"), "{}()"),
            (re.compile(r"^type\s+([A-Za-z_]\w*)\s+(?:struct|interface)"), "type {}")],
    ".rs": [(re.compile(r"^(?:pub(?:\([^)]*\))?\s+)?(?:async\s+)?(?:unsafe\s+)?fn\s+([A-Za-z_]\w*)"), "{}()"),
            (re.compile(r"^(?:pub(?:\([^)]*\))?\s+)?(?:struct|enum|trait)\s+([A-Za-z_]\w*)"), "type {}"),
            (re.compile(r"^impl(?:<[^>]*>)?\s+(.+?)\s*\{?\s*$"), "impl {}")],
}


def _declarations(lines: list[str], name: str, patterns) -> list[Part]:
    starts: list[tuple[int, str]] = []
    for i, line in enumerate(lines, 1):
        for pattern, fmt in patterns:
            if m := pattern.match(line):
                starts.append((i, fmt.format(m.group(1))))
                break
    parts = []
    for k, (line, title) in enumerate(starts):
        end = starts[k + 1][0] - 1 if k + 1 < len(starts) else len(lines)
        while end > line and not lines[end - 1].strip():
            end -= 1
        parts.append(Part(title, 1, line, end, "code"))
    return _with_module_code(parts, lines, name)


def _with_module_code(parts: list[Part], lines: list[str], name: str) -> list[Part]:
    """Imports, constants and scripts between the definitions: sections of their own, if they say something."""
    if not parts:
        return []
    covered = set()
    for p in parts:
        covered.update(range(p.line_from, p.line_to + 1))
    gaps, cur = [], []
    for i in range(1, len(lines) + 1):
        if i in covered:
            if cur:
                gaps.append(cur)
            cur = []
        else:
            cur.append(i)
    if cur:
        gaps.append(cur)
    gaps = [g for g in gaps if sum(1 for i in g if lines[i - 1].strip()) >= MODULE_MIN_LINES]
    module = []
    for g in gaps:
        body = [i for i in g if lines[i - 1].strip()]
        title = name if len(gaps) == 1 else f"{name} (lines {body[0]}–{body[-1]})"
        module.append(Part(title, 1, body[0], body[-1], "code"))
    return sorted(parts + module, key=lambda p: (p.line_from, p.level))
