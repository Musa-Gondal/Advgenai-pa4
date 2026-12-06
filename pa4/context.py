"""Context engineering (A3). YOURS, except count_tokens.

An agent's context grows with every tool result. Two defences:
- truncate_output: keep any single tool result from flooding the context;
- compact_history: when the whole conversation gets too long, replace the middle with a short note.

The hidden tests check the exact rules in the docstrings.
"""
from __future__ import annotations

COMPACT_PREFIX = "[Earlier conversation compacted:"


def count_tokens(messages: list[dict]) -> int:
    """PROVIDED. Rough token count: 4 per message, plus 1 per 4 characters of content and of tool-call names
    and arguments. Deterministic and tokenizer-free; good enough for budgeting."""
    total = 0
    for m in messages:
        total += 4
        if isinstance(m.get("content"), str):
            total += len(m["content"]) // 4
        for tc in m.get("tool_calls") or []:
            fn = tc.get("function", {})
            total += len(fn.get("name", "")) // 4 + len(fn.get("arguments") or "") // 4
    return total


def truncate_output(text: str, max_chars: int = 4000) -> str:
    """Shorten a tool result for the model.

    If len(text) <= max_chars, return it unchanged. Otherwise keep the first max_chars // 2 and the last
    max_chars // 2 characters, joined by the marker f"\\n[... {k} characters omitted ...]\\n", where k is the
    number of characters dropped. (Head and tail both matter: errors are often at the end.)
    """
    if len(text) <= max_chars:
        return text
    half = max_chars // 2
    head = text[:half]
    tail = text[len(text) - half:] if half > 0 else ""
    k = len(text) - len(head) - len(tail)
    return f"{head}\n[... {k} characters omitted ...]\n{tail}"


def compact_history(messages: list[dict], max_tokens: int, count_fn=count_tokens) -> list[dict]:
    """Shrink a conversation to fit max_tokens (as measured by count_fn). Never mutates the input.

    - If count_fn(messages) <= max_tokens, return a new list with the same messages.
    - Otherwise the result is: head + [note] + tail.
      * head: the leading system message(s) plus the first user message (the task). Always kept.
      * tail: the shortest-to-drop suffix of the remaining messages, i.e. start the tail as EARLY as possible
        such that the whole result fits in max_tokens, under one constraint: the tail must not start with a
        'tool' message (a tool result without the assistant message that asked for it is rejected by the
        API). If no start fits, use the latest allowed start, so the last message is always kept.
      * note: one {"role": "user"} message replacing everything dropped. Its content starts with
        COMPACT_PREFIX, says how many messages were removed (f"{k} messages removed"), and lists the tools
        called in them with counts (f"tools used: view_file x3, run_tests x1"). If a run_tests result was
        dropped, it also includes the first line of the latest one (f"last test result: {line}").
    """
    messages = list(messages)
    if count_fn(messages) <= max_tokens:
        return messages

    # head: leading system message(s) + the first user message (the task)
    i = 0
    while i < len(messages) and messages[i].get("role") == "system":
        i += 1
    j = next((k for k in range(i, len(messages)) if messages[k].get("role") == "user"), None)
    if j is None:
        head, rest = messages[:i], messages[i:]
    else:
        head, rest = messages[:i] + [messages[j]], messages[i:j] + messages[j + 1:]

    # Tail starts: never on a tool result (it would lose the assistant message that asked for it). Drop at least one.
    starts = [s for s in range(1, len(rest)) if rest[s].get("role") != "tool"]
    if not starts:
        return messages

    # Which tool produced each tool result, for the note.
    names_by_id = {}
    for m in messages:
        for tc in m.get("tool_calls") or []:
            names_by_id[tc.get("id")] = (tc.get("function") or {}).get("name", "")

    def note_for(start: int) -> dict:
        dropped = rest[:start]
        counts: dict = {}
        last_test = None
        for m in dropped:
            for tc in m.get("tool_calls") or []:
                name = (tc.get("function") or {}).get("name", "") or "?"
                counts[name] = counts.get(name, 0) + 1
            if m.get("role") == "tool":
                name = names_by_id.get(m.get("tool_call_id")) or m.get("name")
                if name == "run_tests" and isinstance(m.get("content"), str):
                    last_test = m["content"]
        tools = ", ".join(f"{n} x{c}" for n, c in counts.items()) or "none"
        text = f"{COMPACT_PREFIX} {len(dropped)} messages removed; tools used: {tools}"
        if last_test is not None:
            first = last_test.splitlines()[0] if last_test.strip() else ""
            text += f"; last test result: {first}"
        text += ". Re-read any file you need before editing it.]"
        return {"role": "user", "content": text}

    for start in starts:  # earliest start that fits = fewest messages dropped
        candidate = head + [note_for(start)] + rest[start:]
        if count_fn(candidate) <= max_tokens:
            return candidate
    start = starts[-1]
    return head + [note_for(start)] + rest[start:]
