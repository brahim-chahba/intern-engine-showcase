"""Discovery primitives: RawPosting validation, normalize(), category/city/remote."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from internship_engine.config import get_config
from internship_engine.discovery.base import (
    RawPosting,
    classify_category,
    detect_remote,
    normalize,
    normalize_city,
)

GEO = get_config().app.geographies


def test_raw_posting_rejects_empty_url_or_title() -> None:
    with pytest.raises(ValidationError):
        RawPosting(source="indeed", job_url="  ", title="X")
    with pytest.raises(ValidationError):
        RawPosting(source="indeed", job_url="https://x", title="")


def test_classify_category_order() -> None:
    assert classify_category("Machine Learning Engineer intern") == "AI_ML"
    assert classify_category("Stage NLP / LLM fine-tuning") == "AI_ML"
    assert classify_category("Data Engineer ETL pipelines") == "Data"
    assert classify_category("Java Spring Boot backend developer") == "Backend"
    assert classify_category("Full Stack web developer") == "Software"
    assert classify_category("Office manager") == "Other"


def test_detect_remote_multilingual() -> None:
    assert detect_remote("100% remote role", GEO) is True
    assert detect_remote("Travail en télétravail partiel", GEO) is True
    assert detect_remote("On-site in Casablanca", GEO) is False


def test_normalize_city_prefers_specific_over_country() -> None:
    assert normalize_city("Casablanca, Morocco", GEO, is_remote=False) == "Casablanca"
    assert normalize_city("Somewhere, Morocco", GEO, is_remote=False) == "Morocco"
    assert normalize_city(None, GEO, is_remote=True) == "remote"
    assert normalize_city("Paris, France", GEO, is_remote=False) is None


def test_normalize_end_to_end() -> None:
    raw = RawPosting(
        source="rekrute",
        job_url="https://example/j1",
        title="Stage Développeur Java Spring Boot",
        company="Acme",
        location="Rabat (Maroc)",
        description="Backend REST. Télétravail possible.",
    )
    normalized = normalize(raw, GEO)
    assert normalized.category == "Backend"
    assert normalized.city == "Rabat"
    assert normalized.is_remote is True  # télétravail in description
    assert normalized.job_url == raw.job_url
