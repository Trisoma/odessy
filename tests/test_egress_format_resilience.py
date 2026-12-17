from __future__ import annotations

import json

from odessy.authority.egress import format_record, read_records


def test_format_record_handles_non_mapping_sent_and_tokens():
    line = format_record(
        {
            "time": "2026-12-15T01:00:00.000+00:00",
            "provider": "openai",
            "model": "gpt-4o",
            "host": "api.openai.com",
            "outcome": "ok",
            "sent": "corrupted",
            "tokens": [1, 2],
        }
    )
    assert "openai/gpt-4o @ api.openai.com" in line
    assert "0 chars" in line
    assert "tokens" not in line


def test_read_records_tolerates_invalid_utf8_bytes(tmp_path):
    log_path = tmp_path / "egress.jsonl"
    valid = json.dumps({"event": "model_request", "outcome": "ok"}).encode("utf-8")
    log_path.write_bytes(b"\xff\xfe not-json\n" + valid + b"\n")

    records = read_records(log_path, limit=10)
    assert records == [{"event": "model_request", "outcome": "ok"}]
