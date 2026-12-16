"""Regression tests for embeddings.unpack handling of truncated or malformed blobs."""
from __future__ import annotations

import pytest

from odessy.application.retrieval.embeddings import pack, unpack


def test_unpack_round_trips_valid_vector() -> None:
    blob = pack([0.25, -0.5, 0.75])
    assert unpack(blob, 3) == pytest.approx([0.25, -0.5, 0.75])


@pytest.mark.parametrize(
    ('blob', 'dims'),
    [
        (b'\x01', 1),
        (b'\x01\x02\x03', 1),
        (b'\x00' * 5, 2),
        (b'\x00' * 8, 3),
        (b'\x00' * 4, -1),
        (None, 2),
    ],
)
def test_unpack_returns_empty_list_for_truncated_or_mismatched_blob(blob, dims: int) -> None:
    assert unpack(blob, dims) == []
