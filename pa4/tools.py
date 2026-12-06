"""The agent's tools (A2, A3). Partly PROVIDED, partly YOURS.

Every tool is a plain function whose first argument is the task directory; the rest are what the model
supplies. Tools return a string for the model. On bad input they raise `ToolError` with a message written
for the model (the tool box turns it into "ERROR: <message>"), so the model can correct itself.

The precise behaviour of each TODO is in its docstring; the hidden tests check exactly that.
"""
from __future__ import annotations

import py_compile
from pathlib import Path

from .tasks import ToolError, resolve_path, run_test_suite, visible_files

VIEW_DEFAULT = 60   # default window of view_file
VIEW_MAX = 200      # largest window view_file will show


# ---------------------------------------------------------------------------------------------------------
# PROVIDED tools
# ---------------------------------------------------------------------------------------------------------
def list_files(task_dir) -> str:
    """Every file the agent may see, one repo-relative path per line."""
    return "\n".join(visible_files(task_dir))


def run_tests(task_dir) -> str:
    """Run the hidden test suite: 'passed: P, failed: F, errors: E' plus short failure lines."""
    return run_test_suite(task_dir).summary()


# ---------------------------------------------------------------------------------------------------------
# YOUR tools (A3: designed for an LLM, not for a human)
# ---------------------------------------------------------------------------------------------------------
def _read_text(task_dir, path) -> tuple[Path, str]:
    p = resolve_path(task_dir, path)
    if not p.is_file():
        raise ToolError(f"no such file: {path}")
    return p, p.read_text(encoding="utf-8")


def view_file(task_dir, path: str, start: int = 1, window: int = VIEW_DEFAULT) -> str:
    """Show a window of a file with line numbers.

    Output: a header line '{path} (lines {a}-{b} of {n})', then one line per file line formatted
    f"{i:>4} | {text}". `start` is clamped into [1, n] and `window` into [1, VIEW_MAX]. An empty file gives
    exactly '{path} (empty file)'. A missing path or a directory raises ToolError('no such file: {path}').
    """
    _, text = _read_text(task_dir, path)
    lines = text.splitlines()
    n = len(lines)
    if n == 0:
        return f"{path} (empty file)"
    start = min(max(_as_int(start, "start"), 1), n)
    window = min(max(_as_int(window, "window"), 1), VIEW_MAX)
    end = min(n, start + window - 1)
    out = [f"{path} (lines {start}-{end} of {n})"]
    out += [f"{i:>4} | {lines[i - 1]}" for i in range(start, end + 1)]
    return "\n".join(out)


def search_code(task_dir, pattern: str, max_hits: int = 30) -> str:
    """Find lines containing `pattern` (plain substring, case-sensitive) in the visible files.

    One hit per line, 'path:line: text', with text stripped and cut to 200 characters, ordered by path then
    line number. At most max_hits hit lines; if there are more, add a final line '[... N more matches]'.
    No hits gives exactly f"no matches for {pattern!r}". An empty pattern raises ToolError. Files that are
    not valid UTF-8 are skipped.
    """
    if not isinstance(pattern, str) or pattern == "":
        raise ToolError("pattern must be a non-empty string")
    max_hits = _as_int(max_hits, "max_hits")
    root = Path(task_dir)
    hits = []
    for rel in visible_files(root):
        try:
            text = (root / rel).read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue
        for i, line in enumerate(text.splitlines(), 1):
            if pattern in line:
                hits.append(f"{rel}:{i}: {line.strip()[:200]}")
    if not hits:
        return f"no matches for {pattern!r}"
    shown = hits[:max(max_hits, 0)]
    if len(hits) > len(shown):
        shown.append(f"[... {len(hits) - len(shown)} more matches]")
    return "\n".join(shown)


def edit_file(task_dir, path: str, old_str: str, new_str: str) -> str:
    """Replace the single occurrence of old_str in a file with new_str.

    old_str must occur exactly once; otherwise raise ToolError(f"old_str must match exactly once, found {k}
    matches") and leave the file alone (an empty old_str counts as 0 matches). For a .py file, if the result
    does not compile, restore the original and raise ToolError whose message starts with
    'edit reverted: syntax error' and contains f"line {n}", n being the line of the error (for example
    'edit reverted: syntax error at line 5: invalid syntax'). On success return f"OK: edited {path}".
    A missing file raises ToolError('no such file: {path}').
    """
    p, text = _read_text(task_dir, path)
    if not isinstance(old_str, str) or not isinstance(new_str, str):
        raise ToolError("old_str and new_str must be strings")
    k = text.count(old_str) if old_str else 0
    if k != 1:
        raise ToolError(f"old_str must match exactly once, found {k} matches")
    _write_checked(p, text, text.replace(old_str, new_str, 1))
    return f"OK: edited {path}"


def edit_lines(task_dir, path: str, start: int, end: int, new_text: str) -> str:
    """Replace lines start..end (1-based, inclusive) with new_text.

    new_text may hold any number of lines; '' deletes the range. end == start - 1 inserts before line
    `start` without removing anything. Valid ranges: 1 <= start <= n + 1 and start - 1 <= end <= n
    (n = number of lines); anything else raises ToolError and leaves the file alone. A trailing newline is
    added to new_text if it lacks one (unless it is ''). Same syntax check and revert as edit_file. On
    success return f"OK: replaced lines {start}-{end} of {path} ({k} new lines)", k = lines in new_text.
    """
    p, text = _read_text(task_dir, path)
    start, end = _as_int(start, "start"), _as_int(end, "end")
    if not isinstance(new_text, str):
        raise ToolError("new_text must be a string")
    lines = text.splitlines(keepends=True)
    n = len(lines)
    if not (1 <= start <= n + 1 and start - 1 <= end <= n):
        raise ToolError(f"invalid line range {start}-{end}: the file has {n} lines; use 1 <= start <= {n + 1} "
                        f"and start - 1 <= end <= {n} (end = start - 1 inserts before line start)")
    if new_text and not new_text.endswith("\n"):
        new_text += "\n"
    before = lines[:start - 1]
    if before and not before[-1].endswith(("\n", "\r")):
        before[-1] += "\n"   # inserting after a last line that had no newline
    _write_checked(p, text, "".join(before) + new_text + "".join(lines[end:]))
    k = len(new_text.splitlines())
    return f"OK: replaced lines {start}-{end} of {path} ({k} new lines)"


def _as_int(value, name: str) -> int:
    """Accept ints (and integer-looking strings, which models sometimes send); refuse anything else."""
    if isinstance(value, bool):
        raise ToolError(f"{name} must be an integer")
    if isinstance(value, int):
        return value
    if isinstance(value, float) and value.is_integer():
        return int(value)
    if isinstance(value, str):
        try:
            return int(value.strip())
        except ValueError:
            pass
    raise ToolError(f"{name} must be an integer, got {value!r}")


def _write_checked(p: Path, original: str, new: str) -> None:
    """Write `new` to p; for a .py file, revert to `original` if it no longer compiles."""
    p.write_text(new, encoding="utf-8")
    if p.suffix != ".py":
        return
    try:
        compile(new, str(p), "exec", dont_inherit=True)
    except SyntaxError as e:
        p.write_text(original, encoding="utf-8")
        raise ToolError(f"edit reverted: syntax error at line {e.lineno}: {e.msg}. The file is unchanged; "
                        f"view it and try again.") from None
    except ValueError as e:  # e.g. null bytes
        p.write_text(original, encoding="utf-8")
        raise ToolError(f"edit reverted: syntax error at line 1: {e}") from None


# ---------------------------------------------------------------------------------------------------------
# Tool specs (OpenAI function-calling format). Two are PROVIDED; the other four are YOURS (A3).
# ---------------------------------------------------------------------------------------------------------
def _spec(name: str, description: str, properties: dict, required: list[str]) -> dict:
    return {"type": "function", "function": {
        "name": name, "description": description,
        "parameters": {"type": "object", "properties": properties, "required": required}}}


LIST_FILES_SPEC = _spec("list_files", "List every file in the repository you can see (tests are hidden).", {}, [])
RUN_TESTS_SPEC = _spec("run_tests", "Run the hidden test suite. Returns pass/fail counts and short failure "
                       "lines. Run it after every change.", {}, [])

# Descriptions are the only manual the model gets. mcp_server.py reuses these texts, so the agent sees the same
# tools whether they are called in-process or over MCP.
TOOL_DESCRIPTIONS = {
    "view_file": (f"Show part of a file with line numbers ('  12 | code'). Shows `window` lines (default "
                  f"{VIEW_DEFAULT}, max {VIEW_MAX}) starting at line `start`; the header says which lines you see "
                  f"and how many the file has. Use the line numbers with edit_lines."),
    "search_code": ("Find every line containing `pattern` (plain text, case-sensitive, not a regex) in the "
                    "repository. Returns 'path:line: text' hits. Use it to locate a function, a name or an error "
                    "message before viewing the file."),
    "edit_file": ("Replace one exact snippet of a file. `old_str` must appear exactly once in the file (copy it "
                  "exactly, including indentation and without line-number prefixes; add surrounding lines to make "
                  "it unique). It is replaced by `new_str`. A Python edit that breaks the syntax is reverted and "
                  "the error is shown."),
    "edit_lines": ("Replace lines start..end (1-based, inclusive, as shown by view_file) of a file with "
                   "`new_text`, which may have any number of lines (give full lines with their indentation; "
                   "'' deletes the lines). Use end = start - 1 to insert before line start without deleting. A "
                   "Python edit that breaks the syntax is reverted and the error is shown. Line numbers shift "
                   "after an edit: view the file again before the next edit_lines."),
}
PARAM_DESCRIPTIONS = {
    "path": "Repository-relative file path, e.g. 'src/app.py'.",
    "start": "First line number (1-based).",
    "window": f"Number of lines to show (1-{VIEW_MAX}).",
    "pattern": "Plain text to search for.",
    "max_hits": "Maximum number of hits to list.",
    "old_str": "The exact text to replace; must occur exactly once in the file.",
    "new_str": "The replacement text.",
    "end": "Last line number to replace (inclusive); start - 1 to insert.",
    "new_text": "The new lines (full lines with indentation); '' deletes the range.",
}


def _p(name: str, typ: str, default=None) -> dict:
    prop = {"type": typ, "description": PARAM_DESCRIPTIONS[name]}
    if default is not None:
        prop["default"] = default
    return prop


VIEW_FILE_SPEC = _spec("view_file", TOOL_DESCRIPTIONS["view_file"],
                       {"path": _p("path", "string"), "start": _p("start", "integer", 1),
                        "window": _p("window", "integer", VIEW_DEFAULT)}, ["path"])
SEARCH_CODE_SPEC = _spec("search_code", TOOL_DESCRIPTIONS["search_code"],
                         {"pattern": _p("pattern", "string"), "max_hits": _p("max_hits", "integer", 30)}, ["pattern"])
EDIT_FILE_SPEC = _spec("edit_file", TOOL_DESCRIPTIONS["edit_file"],
                       {"path": _p("path", "string"), "old_str": _p("old_str", "string"),
                        "new_str": _p("new_str", "string")}, ["path", "old_str", "new_str"])
EDIT_LINES_SPEC = _spec("edit_lines", TOOL_DESCRIPTIONS["edit_lines"],
                        {"path": _p("path", "string"), "start": _p("start", "integer"), "end": _p("end", "integer"),
                         "new_text": _p("new_text", "string")}, ["path", "start", "end", "new_text"])

TOOL_SPECS = [
    LIST_FILES_SPEC,
    VIEW_FILE_SPEC,
    SEARCH_CODE_SPEC,
    EDIT_FILE_SPEC,
    EDIT_LINES_SPEC,
    RUN_TESTS_SPEC,
]

TOOL_FUNCTIONS = {"list_files": list_files, "view_file": view_file, "search_code": search_code,
                  "edit_file": edit_file, "edit_lines": edit_lines, "run_tests": run_tests}


# ---------------------------------------------------------------------------------------------------------
# PROVIDED: naive tools for the A3 interface ablation (what a human-style API looks like to an LLM)
# ---------------------------------------------------------------------------------------------------------
def read_file(task_dir, path: str) -> str:
    """Return the whole file, no line numbers."""
    return _read_text(task_dir, path)[1]


def write_file(task_dir, path: str, content: str) -> str:
    """Overwrite an existing file completely. No syntax check. It never creates files: a new file such as a
    conftest.py could change how the hidden tests run."""
    p = resolve_path(task_dir, path)
    if not p.is_file():
        raise ToolError(f"no such file: {path}")
    p.write_text(content, encoding="utf-8")
    return f"OK: wrote {path}"


NAIVE_SPECS = [
    LIST_FILES_SPEC,
    _spec("read_file", "Read a whole file.", {"path": {"type": "string"}}, ["path"]),
    _spec("write_file", "Overwrite an existing file with new content.", {"path": {"type": "string"},
                                                               "content": {"type": "string"}}, ["path", "content"]),
    RUN_TESTS_SPEC,
]
NAIVE_FUNCTIONS = {"list_files": list_files, "read_file": read_file, "write_file": write_file,
                   "run_tests": run_tests}


# ---------------------------------------------------------------------------------------------------------
# PROVIDED: a tool box binds tools to one task directory
# ---------------------------------------------------------------------------------------------------------
class LocalToolBox:
    """Tools for one task, called in-process. `specs` go to the model; `call` runs one tool.

    call() returns the tool's string, or "ERROR: <message>" for a ToolError or bad arguments. Any other
    exception propagates: your agent loop must catch it (A1).
    """

    def __init__(self, task_dir, specs: list | None = None, functions: dict | None = None):
        self.task_dir = Path(task_dir)
        self.specs = TOOL_SPECS if specs is None else specs
        self.functions = TOOL_FUNCTIONS if functions is None else functions

    @property
    def names(self) -> list[str]:
        return [s["function"]["name"] for s in self.specs]

    def call(self, name: str, args: dict) -> str:
        fn = self.functions[name]
        try:
            return fn(self.task_dir, **args)
        except ToolError as e:
            return f"ERROR: {e}"
        except TypeError as e:
            return f"ERROR: bad arguments for {name}: {e}"


def naive_toolbox(task_dir) -> LocalToolBox:
    return LocalToolBox(task_dir, NAIVE_SPECS, NAIVE_FUNCTIONS)
