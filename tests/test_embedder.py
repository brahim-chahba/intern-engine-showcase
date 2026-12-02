"""Embedder contract, deterministic fake, content-hash cache."""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path

import pytest

from internship_engine.matching.embedder import (
    CachingEmbedder,
    EmbeddingCache,
    HashingEmbedder,
    Vector,
    cosine_similarity,
    tokenize,
)


def test_cosine_basics() -> None:
    assert cosine_similarity([1.0, 0.0], [1.0, 0.0]) == pytest.approx(1.0)
    assert cosine_similarity([1.0, 0.0], [0.0, 1.0]) == pytest.approx(0.0)
    assert cosine_similarity([0.0, 0.0], [1.0, 1.0]) == 0.0  # zero vector guarded
    with pytest.raises(ValueError):
        cosine_similarity([1.0], [1.0, 0.0])


def test_tokenize_keeps_tech_tokens() -> None:
    assert tokenize("Spring Boot, Python & C++") == ["spring", "boot", "python", "c++"]


def test_hashing_embedder_is_deterministic_and_overlap_aware() -> None:
    emb = HashingEmbedder(dim=64)
    a1, a2 = emb.encode(["python java spring", "python java spring"])
    assert a1 == a2  # deterministic

    cv, close, far = emb.encode(
        ["python java backend", "python backend developer", "marketing brand strategy"]
    )
    assert cosine_similarity(cv, close) > cosine_similarity(cv, far)


def test_embedding_cache_roundtrip(tmp_path: Path) -> None:
    path = tmp_path / "emb.json"
    cache = EmbeddingCache(path)
    assert cache.get("m", "hello") is None
    cache.set("m", "hello", [1.0, 2.0, 3.0])
    cache.save()

    reloaded = EmbeddingCache(path)
    assert reloaded.get("m", "hello") == [1.0, 2.0, 3.0]
    assert reloaded.get("other-model", "hello") is None  # key includes model name


class _CountingEmbedder:
    """Embedder that records how many texts it actually encoded."""

    def __init__(self) -> None:
        self.calls = 0

    @property
    def name(self) -> str:
        return "counting"

    @property
    def dim(self) -> int:
        return 4

    def encode(self, texts: Sequence[str]) -> list[Vector]:
        self.calls += len(texts)
        return [[float(len(t)), 0.0, 0.0, 0.0] for t in texts]


def test_caching_embedder_never_re_embeds(tmp_path: Path) -> None:
    inner = _CountingEmbedder()
    caching = CachingEmbedder(inner, EmbeddingCache(tmp_path / "c.json"))

    caching.encode(["alpha", "beta"])
    assert inner.calls == 2
    assert caching.encoded_count == 2

    # "alpha" is cached; only "gamma" is new.
    caching.encode(["alpha", "gamma"])
    assert caching.encoded_count == 1
    assert inner.calls == 3
