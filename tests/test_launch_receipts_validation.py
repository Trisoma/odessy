from __future__ import annotations

import json

import pytest

from odessy.setup import launch_receipts


def _init_installation(tmp_path):
    root = (tmp_path / "install").resolve()
    root.mkdir()
    active_version = "a" * 32
    (root / "installation.json").write_text(
        json.dumps(
            {
                "schema_version": 1,
                "root": str(root),
                "id": "1" * 32,
                "active": active_version,
                "versions": {active_version: {}},
            }
        ),
        encoding="utf-8",
    )
    return root


@pytest.mark.parametrize("payload", ["[]", '"text"', "123", "null"])
def test_status_and_acknowledge_reject_non_dict_receipt_json(tmp_path, payload):
    root = _init_installation(tmp_path)
    bad_id = "b" * 32
    receipts_dir = root / "launch-receipts"
    receipts_dir.mkdir()
    (receipts_dir / f"{bad_id}.json").write_text(payload, encoding="utf-8")

    with pytest.raises(ValueError, match="invalid launch receipt"):
        launch_receipts.status(root, bad_id)

    with pytest.raises(ValueError, match="invalid launch receipt"):
        launch_receipts.acknowledge(root, bad_id, "ready")


def test_pending_skips_non_dict_receipt_json(tmp_path):
    root = _init_installation(tmp_path)
    valid_id = "c" * 32
    corrupt_id = "b" * 32

    launch_receipts.prepare(root, valid_id)
    (root / "launch-receipts" / f"{corrupt_id}.json").write_text(
        '["not", "an", "object"]',
        encoding="utf-8",
    )

    assert launch_receipts.pending(root) == {"launch_ids": [valid_id]}
