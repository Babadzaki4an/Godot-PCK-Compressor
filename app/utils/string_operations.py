from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class _Token:
    value: str
    start: int
    end: int


_OPERATORS = (
    ">>>=", "**=", "&&=", "||=", "??=", "===", "!==", ">>>", "<<=", ">>=",
    "=>", "==", "!=", "<=", ">=", "++", "--", "&&", "||", "??", "?.",
    "+=", "-=", "*=", "/=", "%=", "&=", "|=", "^=", "**", "<<", ">>", "...",
)


def _scan_quoted(source: str, start: int, quote: str) -> int:
    i = start + 1
    while i < len(source):
        if source[i] == "\\":
            i += 2
        elif source[i] == quote:
            return i + 1
        else:
            i += 1
    return len(source)


def _scan_template(source: str, start: int) -> int:
    # Entire template literal is exact: whitespace inside it is significant.
    i = start + 1
    while i < len(source):
        if source[i] == "\\":
            i += 2
        elif source[i] == "`":
            return i + 1
        else:
            i += 1
    return len(source)


def _tokens(source: str) -> list[_Token]:
    tokens = []
    i = 0
    while i < len(source):
        c = source[i]
        if c.isspace():
            i += 1
            continue
        if source.startswith("//", i):
            end = source.find("\n", i + 2)
            i = len(source) if end < 0 else end + 1
            continue
        if source.startswith("/*", i):
            end = source.find("*/", i + 2)
            i = len(source) if end < 0 else end + 2
            continue

        start = i
        if c in ("'", '"'):
            i = _scan_quoted(source, i, c)
        elif c == "`":
            i = _scan_template(source, i)
        elif c.isalpha() or c in "_$" or ord(c) > 127:
            i += 1
            while i < len(source):
                x = source[i]
                if x.isalnum() or x in "_$" or ord(x) > 127:
                    i += 1
                else:
                    break
        elif c.isdigit():
            i += 1
            while i < len(source) and (source[i].isalnum() or source[i] in "._"):
                i += 1
        else:
            op = next((op for op in _OPERATORS if source.startswith(op, i)), None)
            i += len(op) if op else 1
        tokens.append(_Token(source[start:i], start, i))
    return tokens


def find_spans_ignoring_whitespace(content: str, find: str) -> list[tuple[int, int]]:
    """Find token-exact matches while ignoring whitespace and comments."""
    needle = _tokens(find)
    haystack = _tokens(content)
    if not needle or len(needle) > len(haystack):
        return []
    expected = [t.value for t in needle]
    actual = [t.value for t in haystack]
    spans = []
    for i in range(len(actual) - len(expected) + 1):
        if actual[i:i + len(expected)] == expected:
            spans.append((haystack[i].start, haystack[i + len(expected) - 1].end))
    return spans


def _find_span(content: str, find: str) -> tuple[int, int] | None:
    spans = find_spans_ignoring_whitespace(content, find)
    return spans[0] if spans else None


def replace_ignoring_whitespace(content: str, find: str, change: str) -> str:
    span = _find_span(content, find)
    if span is None:
        return content
    start, end = span
    return content[:start] + change + content[end:]


def insert_after_ignoring_whitespace(content: str, find: str, insert_text: str) -> str:
    span = _find_span(content, find)
    if span is None:
        return content
    return content[:span[1]] + insert_text + content[span[1]:]


def insert_before_ignoring_whitespace(content: str, find: str, insert_text: str) -> str:
    span = _find_span(content, find)
    if span is None:
        return content
    return content[:span[0]] + insert_text + content[span[0]:]
