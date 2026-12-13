from __future__ import annotations

import io

from odessy.application.retrieval.chunker import chunk_document


def test_python_with_null_bytes_falls_back_instead_of_raising_value_error() -> None:
    text = "def ok():\n    return 'a\x00b'\n"
    chunks = chunk_document(text, suffix=".py")

    assert len(chunks) == 1
    assert chunks[0]["symbol_name"] is None
    assert chunks[0]["start_line"] == 1
    assert chunks[0]["end_line"] == 2
    lines = io.StringIO(text, newline="").readlines()
    assert chunks[0]["text"] == "".join(lines)
