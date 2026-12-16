"""Optional text embeddings, and the fusion that combines them with keywords.

Nothing here runs unless a caller hands ``RetrievalService`` a backend. With no
backend, a project keeps exactly its keyword behaviour: no vector row is written and
``retrieve`` never touches this module. That is the default because a backend means
an explicit choice to enable semantic retrieval.

A backend is a name, a width and a function, so a local model, an embedding endpoint
and a test double are the same object. The width and the name are both stored with
every vector: vectors from one model are meaningless next to another model's query,
so a project indexed by one model is never searched with another's.
"""
from __future__ import annotations

import math
from array import array
from dataclasses import dataclass
from typing import Callable, Iterable, Sequence

try:  # optional: the vector path works without it, just slower
    import numpy as _numpy
except ImportError:  # pragma: no cover - exercised by the fallback test
    _numpy = None

#: Reciprocal-rank fusion constant from the original TREC work. 60 damps the head of
#: both lists enough that agreement between them outweighs either one's score.
RRF_K = 60


class EmbeddingUnavailable(Exception):
    """A desktop-safe fallback reason for an unavailable local encoder."""


@dataclass(frozen=True)
class EmbeddingBackend:
    """A named embedding function that returns unit vectors.

    Normalising on the way out is what makes cosine similarity a plain dot product,
    and keeps the stored bytes small enough to stay in SQLite as a BLOB.
    """

    model_id: str
    dims: int
    embed: Callable[[Sequence[str]], Sequence[Sequence[float]]]

    embed_query: Callable[[Sequence[str]], Sequence[Sequence[float]]] | None = None
    check_assets: Callable[[], None] | None = None
    check_ready: Callable[[], None] | None = None

    def __call__(self, texts: Sequence[str], *, query=False) -> list[list[float]]:
        texts = list(texts)
        if self.check_assets is not None:
            self.check_assets()
        encode = self.embed_query if query and self.embed_query is not None else self.embed
        raw_vectors = list(encode(texts))
        if len(raw_vectors) != len(texts):
            raise ValueError(f'{self.model_id} returned a vector count of {len(raw_vectors)}, '
                             f'expected {len(texts)}')
        vectors = []
        for raw in raw_vectors:
            values = [float(value) for value in raw]
            if len(values) != self.dims:
                raise ValueError(f'{self.model_id} returned {len(values)} dimensions, '
                                 f'expected {self.dims}')
            if not all(math.isfinite(value) for value in values):
                raise ValueError(f'{self.model_id} returned non-finite coordinates')
            norm = math.hypot(*values) or 1.0
            vectors.append([value / norm for value in values])
        return vectors


def pack(vector: Iterable[float]) -> bytes:
    """A vector as float32 bytes, the smallest form SQLite stores cheaply."""

    return array('f', vector).tobytes()


def unpack(blob: bytes, dims: int) -> list[float]:
    if dims < 0 or not isinstance(blob, (bytes, bytearray, memoryview)):
        return []
    values = array('f')
    if len(blob) != dims * values.itemsize:
        return []
    values.frombytes(blob)
    return values.tolist()


def dot(query: Sequence[float], vectors: Sequence[Sequence[float]]) -> list[float]:
    """Similarity of one query vector to many stored ones."""

    if not vectors:
        return []
    if _numpy is not None:
        matrix = _numpy.asarray(vectors, dtype='float32')
        return (_numpy.asarray(query, dtype='float32') @ matrix.T).tolist()
    return [sum(a * b for a, b in zip(query, vector)) for vector in vectors]


def rrf(rankings: Sequence[Sequence[str]], *, k: int = RRF_K) -> list[tuple[str, float]]:
    """Fuse ranked key lists into one: ``sum(1 / (k + rank))``, best first.

    Only the order matters, so a BM25 score and a cosine similarity can be combined
    without pretending the two numbers are comparable.
    """

    scores: dict[str, float] = {}
    for ranking in rankings:
        for rank, key in enumerate(ranking, start=1):
            scores[key] = scores.get(key, 0.0) + 1.0 / (k + rank)
    return sorted(scores.items(), key=lambda item: (-item[1], item[0]))
