"""Config loading: real YAML validates; malformed/missing config fails loudly."""

from __future__ import annotations

from pathlib import Path

import pytest
from pydantic import ValidationError

from internship_engine.config import Settings, get_config, load_config


def test_load_real_config() -> None:
    cfg = load_config()  # repo config/ dir

    assert cfg.app.matching.shortlist_size == 15
    assert cfg.app.matching.boosts.target_company == 15
    assert cfg.app.geographies.include_remote is True
    assert "Spring Boot" in cfg.search_terms.target_stack
    names = {c.name for c in cfg.target_companies.companies}
    assert "Freterium" in names


def test_get_config_is_cached() -> None:
    assert get_config() is get_config()


def test_missing_config_dir_raises(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        load_config(tmp_path)


def test_malformed_settings_rejected(tmp_path: Path) -> None:
    # Unknown key under a strict model must be rejected (typo guard).
    (tmp_path / "settings.yaml").write_text(
        "geographies:\n  cities: [Casablanca]\n  include_remote: true\n"
        "  remote_keywords: [remote]\n  bogus_key: 1\n",
        encoding="utf-8",
    )
    with pytest.raises(ValidationError):
        load_config(tmp_path)


def test_settings_defaults_and_override(monkeypatch: pytest.MonkeyPatch) -> None:
    # _env_file=None ignores the developer's local .env so we test code defaults.
    monkeypatch.delenv("DB_SCHEMA", raising=False)
    settings = Settings(_env_file=None)
    assert settings.db_schema == "internship"

    monkeypatch.setenv("DB_SCHEMA", "test_schema")
    overridden = Settings(_env_file=None)
    assert overridden.db_schema == "test_schema"
