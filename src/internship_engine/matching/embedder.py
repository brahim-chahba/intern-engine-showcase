"""Embeddings behind an interface, cached by content hash (CLAUDE.md §5).

``Embedder`` is the contract. The real implementation wraps ``sentence-transformers``
(the ``ml`` extra); a deterministic ``HashingEmbedder`` stands in for tests and offline
runs so no unit test downloads a model or hits the network (CLAUDE.md §4). The
``CachingEmbedder`` persists vectors keyed by ``sha256(model + text)`` and never
re-embeds unchanged text.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
from collections.abc import Sequence
from pathlib import Path
from typing import Protocol, runtime_checkable

#: A single embedding vector.
Vector = list[float]

_TOKEN_RE = re.compile(r"[a-zA-Z0-9+#]{2,}")


def tokenize(text: str) -> list[str]:
    """Lowercase alphanumeric tokens (keeps ``c++``/``c#``-ish tokens)."""
    return _TOKEN_RE.findall(text.lower())


def cosine_similarity(a: Sequence[float], b: Sequence[float]) -> float:
    """Cosine similarity in pure Python (no numpy needed in the core path)."""
    if len(a) != len(b):
        raise ValueError(f"vector length mismatch: {len(a)} != {len(b)}")
    dot = sum(x * y for x, y in zip(a, b, strict=True))
    norm_a = math.sqrt(sum(x * x for x in a))
    norm_b = math.sqrt(sum(y * y for y in b))
    if norm_a == 0.0 or norm_b == 0.0:
        return 0.0
    return dot / (norm_a * norm_b)


@runtime_checkable
class Embedder(Protocol):
    """Encodes text into fixed-dimension vectors."""

    @property
    def name(self) -> str: ...

    @property
    def dim(self) -> int: ...

    def encode(self, texts: Sequence[str]) -> list[Vector]: ...


class HashingEmbedder:
    """Deterministic bag-of-words embedding via the hashing trick.

    No model, no network: identical text yields identical vectors and token overlap
    drives cosine, which is enough to test scoring/ranking offline.
    """

    def __init__(self, dim: int = 64, name: str = "hashing-test") -> None:
        self._dim = dim
        self._name = name

    @property
    def name(self) -> str:
        return self._name

    @property
    def dim(self) -> int:
        return self._dim

    def encode(self, texts: Sequence[str]) -> list[Vector]:
        return [self._embed(text) for text in texts]

    def _embed(self, text: str) -> Vector:
        vec = [0.0] * self._dim
        for token in tokenize(text):
            idx = int(hashlib.sha1(token.encode("utf-8")).hexdigest(), 16) % self._dim
            vec[idx] += 1.0
        return vec


class SentenceTransformerEmbedder:
    """Real embedder backed by ``sentence-transformers`` (requires the ``ml`` extra)."""

    def __init__(self, model_name: str) -> None:
        try:
            from sentence_transformers import SentenceTransformer
        except ImportError as exc:  # pragma: no cover - exercised only without the extra
            raise RuntimeError(
                "sentence-transformers is not installed. Run: pip install -e '.[ml]'"
            ) from exc
        self._model_name = model_name
        self._model = SentenceTransformer(model_name)

    @property
    def name(self) -> str:
        return self._model_name

    @property
    def dim(self) -> int:
        return int(self._model.get_sentence_embedding_dimension())

    def encode(self, texts: Sequence[str]) -> list[Vector]:
        rows = self._model.encode(list(texts), normalize_embeddings=True)
        return [[float(x) for x in row] for row in rows]


class EmbeddingCache:
    """On-disk cache of vectors keyed by ``sha256(model + text)`` (JSON-backed)."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self._data: dict[str, Vector] = {}
        if path.exists():
            raw: dict[str, list[float]] = json.loads(path.read_text(encoding="utf-8"))
            self._data = {key: [float(x) for x in vec] for key, vec in raw.items()}

    @staticmethod
    def _key(model: str, text: str) -> str:
        digest = hashlib.sha256()
        digest.update(model.encode("utf-8"))
        digest.update(b"\x00")
        digest.update(text.strip().encode("utf-8"))
        return digest.hexdigest()

    def get(self, model: str, text: str) -> Vector | None:
        return self._data.get(self._key(model, text))

    def set(self, model: str, text: str, vector: Vector) -> None:
        self._data[self._key(model, text)] = list(vector)

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(self._data), encoding="utf-8")


class CachingEmbedder:
    """Wraps an :class:`Embedder`, serving cached vectors and embedding only misses."""

    def __init__(self, inner: Embedder, cache: EmbeddingCache) -> None:
        self._inner = inner
        self._cache = cache
        #: how many texts were actually sent to ``inner`` on the last ``encode``.
        self.encoded_count = 0

    @property
    def name(self) -> str:
        return self._inner.name

    @property
    def dim(self) -> int:
        return self._inner.dim

    def encode(self, texts: Sequence[str]) -> list[Vector]:
        cached: list[Vector | None] = [self._cache.get(self._inner.name, t) for t in texts]
        missing = [i for i, vec in enumerate(cached) if vec is None]
        self.encoded_count = len(missing)
        if missing:
            computed = self._inner.encode([texts[i] for i in missing])
            for i, vec in zip(missing, computed, strict=True):
                self._cache.set(self._inner.name, texts[i], vec)
                cached[i] = vec
            self._cache.save()
        return [vec for vec in cached if vec is not None]


def build_default_embedder(model_name: str, cache_path: Path) -> CachingEmbedder:
    """The production embedder: real model + on-disk content-hash cache."""
    return CachingEmbedder(SentenceTransformerEmbedder(model_name), EmbeddingCache(cache_path))
