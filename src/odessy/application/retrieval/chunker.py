"""Split a document at the boundaries its structure provides.

A fixed-size character window cuts a function in half, so a citation can quote a
fragment that begins mid-statement and a question about one symbol has to match
several unrelated chunks. Python files are split at class and function definitions
with the standard library's ``ast`` (no new dependency); Markdown is split at ATX
headings. Everything else, and any definition longer than the cap, falls back to
overlapping windows that still end on line boundaries.

Every chunk keeps its 1-based line range and, when it has one, the symbol or heading
it came from. The text is always a contiguous slice of the document, so a cited line
range is literally true.
"""
from __future__ import annotations

import ast
import io
import re

CHUNK_CHARS = 2000
OVERLAP_CHARS = 200
_HEADING = re.compile(r'^(#{1,6})\s+(.+?)\s*$')


def chunk_document(text, *, suffix=''):
    """Chunks of ``text``: ``seq``, line range, ``chars``, ``text``, ``symbol_name``."""

    if not isinstance(text, str) or not text:
        return []
    if suffix in ('.py', '.pyi'):
        spans = _python_spans(text)
    elif suffix in ('.md', '.markdown', '.rst'):
        spans = _heading_spans(text)
    else:
        spans = [(1, _line_count(text), None)]
    return _build(text, spans)


def _source_lines(text):
    # Match AST line numbers while preserving CR, LF and CRLF byte for byte.
    # str.splitlines() also splits controls and Unicode separators inside a line.
    return io.StringIO(text, newline='').readlines()


def _line_count(text):
    return max(1, len(_source_lines(text)))


def _python_spans(text):
    """Top-level definitions in order, with the module code between them.

    Nested classes and methods stay inside their parent's chunk: a method quoted
    without its class is usually the wrong context. Only a span that is itself too
    long is split further, and the pieces keep the parent's name.
    """

    try:
        tree = ast.parse(text)
    except (SyntaxError, ValueError):
        return [(1, _line_count(text), None)]
    spans, cursor = [], 1
    for node in tree.body:
        if not isinstance(node, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        start = min([node.lineno] + [item.lineno for item in node.decorator_list])
        end = getattr(node, 'end_lineno', None) or start
        if start > cursor:
            spans.append((cursor, start - 1, None))
        spans.append((start, end, node.name))
        cursor = end + 1
    spans.append((cursor, _line_count(text), None))
    return spans


def _heading_spans(text):
    """One span per heading, with the body that follows it."""

    lines = _source_lines(text)
    spans, cursor, title = [], 1, None
    for number, line in enumerate(lines, start=1):
        match = _HEADING.match(line)
        if not match:
            continue
        if number > cursor:
            spans.append((cursor, number - 1, title))
        cursor, title = number, match.group(2)
    spans.append((cursor, _line_count(text), title))
    return spans


def _window_end(first, last, lines):
    """The last line a window starting at ``first`` may include."""

    size = 0
    cursor = first
    while cursor <= last:
        size += len(lines[cursor - 1])
        if size > CHUNK_CHARS and cursor > first:
            return cursor - 1
        cursor += 1
    return last


def _windows(first, last, lines):
    """Overlapping windows that never cut a line in half."""

    spans = []
    while first <= last:
        end = _window_end(first, last, lines)
        spans.append((first, end))
        if end >= last:
            break
        carry, cursor = 0, end
        while cursor > first and carry < OVERLAP_CHARS:
            carry += len(lines[cursor - 1])
            cursor -= 1
        first = max(cursor + 1, first + 1)
    return spans


def _build(text, spans):
    lines = _source_lines(text)
    chunks = []
    for start, end, symbol in spans:
        start = max(1, start)
        end = min(max(start, end), len(lines))
        if start > len(lines):
            continue
        body_length = sum(len(line) for line in lines[start - 1:end])
        pieces = ([(start, end)] if body_length <= CHUNK_CHARS
                  else _windows(start, end, lines))
        for first, last in pieces:
            body = ''.join(lines[first - 1:last])
            if not body.strip():
                continue
            chunks.append({'seq': len(chunks), 'start_line': first, 'end_line': last,
                           'chars': len(body), 'text': body, 'symbol_name': symbol})
    return chunks
