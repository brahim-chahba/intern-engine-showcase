"""Configuration: secrets from the environment, settings from validated YAML.

Nothing crosses a module boundary as a raw dict (CLAUDE.md §4). Env/secrets are
parsed by :class:`Settings`; the ``config/*.yaml`` files are parsed into the typed
models below by :func:`load_config`. Malformed config fails loudly at load time
rather than poisoning a run.
"""

from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field
from pydantic_settings import BaseSettings, SettingsConfigDict

# Repo root = three levels up from this file (src/internship_engine/config.py), but
# overridable via $IE_HOME so data/CV/export paths resolve correctly when the package
# is installed / run inside a container (where the source tree isn't the repo root).
_IE_HOME = os.environ.get("IE_HOME")
REPO_ROOT = Path(_IE_HOME) if _IE_HOME else Path(__file__).resolve().parents[2]
# Config dir defaults to <repo>/config, overridable via $IE_CONFIG_DIR likewise.
DEFAULT_CONFIG_DIR = (
    Path(os.environ["IE_CONFIG_DIR"]) if os.environ.get("IE_CONFIG_DIR") else REPO_ROOT / "config"
)


# ---------------------------------------------------------------------------
# Secrets / runtime environment (.env)
# ---------------------------------------------------------------------------
class Settings(BaseSettings):
    """Secrets and runtime knobs, sourced from environment / ``.env``."""

    model_config = SettingsConfigDict(
        env_file=".env", env_file_encoding="utf-8", extra="ignore", case_sensitive=False
    )

    database_url: str = "postgresql+psycopg2://airflow:airflow@localhost:5432/airflow"
    db_schema: str = "internship"

    indeed_api_key: str | None = None
    # Aggregator APIs (documented; register and accept their terms first).
    adzuna_app_id: str | None = None
    adzuna_app_key: str | None = None
    jooble_api_key: str | None = None  # jooble.org (US)
    # Jooble issues one key per country site; each works only on its own host.
    jooble_api_key_ma: str | None = None  # ma.jooble.org
    jooble_api_key_fr: str | None = None  # fr.jooble.org

    # Phone push alerts for the candidate; no employer-contact capability exists.
    # The scheduled run pushes freshly discovered high-fit roles to Discord (preferred)
    # or Telegram.
    discord_webhook_url: str | None = None
    telegram_bot_token: str | None = None
    telegram_chat_id: str | None = None

    log_level: str = "INFO"
    env: str = "dev"


# ---------------------------------------------------------------------------
# settings.yaml
# ---------------------------------------------------------------------------
class _Strict(BaseModel):
    """Base for settings.yaml models: reject unknown keys to catch typos."""

    model_config = ConfigDict(extra="forbid")


class Geographies(_Strict):
    cities: list[str]
    include_remote: bool
    remote_keywords: list[str]
    #: Countries to surface first (alerts, report), in order; others follow.
    priority_countries: list[str] = Field(default_factory=lambda: ["MA", "FR", "NL"])


class MatchingWeights(_Strict):
    cosine: float


class MatchingBoosts(_Strict):
    is_intern_or_pfe: int
    target_stack: int
    is_remote: int
    recent_7d: int
    target_company: int
    #: Extra points per country code (e.g. MA: 15) — how the priority shows in scores.
    country: dict[str, int] = Field(default_factory=dict)


class MatchingConfig(_Strict):
    embedding_model: str
    shortlist_size: int
    weights: MatchingWeights
    boosts: MatchingBoosts
    min_score_to_surface: int


class SearchRegion(_Strict):
    """One place to search. ``country_indeed`` is the jobspy country for Indeed/Glassdoor;
    ``is_remote`` filters to remote roles (used for US/worldwide remote search)."""

    location: str
    country_indeed: str
    is_remote: bool = False


class DiscoveryConfig(_Strict):
    results_wanted_per_term: int
    hours_old: int
    sources: list[str]
    # Where to search (Morocco + remote US/worldwide). One failing region fails soft.
    regions: list[SearchRegion]
    # Drop postings whose location/title matches any of these (e.g. exclude India).
    exclude_location_keywords: list[str] = Field(default_factory=list)
    #: User decision 2026-11-29: also run the HTML/jobspy scrapers of portals without a
    #: feed or API (catalog access "manual_or_alerts"/"discovery_only"). No logins and no
    #: block/CAPTCHA workarounds either way.
    allow_scrapers: bool = False


class Paths(_Strict):
    cv_base: str
    # One CV per target position (``<name>.md|.txt|.tex``); ranking picks the best per job.
    cv_variants_dir: str = "cv/variants"
    connections_csv: str
    exports_dir: str


class AdzunaConfig(_Strict):
    #: Adzuna country code -> space-separated words for ``what_or``.
    queries: dict[str, str] = Field(default_factory=dict)
    category: str | None = None
    max_days_old: int = 14


class JoobleQuery(_Strict):
    host: str
    keywords: str
    location: str


class JoobleConfig(_Strict):
    queries: list[JoobleQuery] = Field(default_factory=list)


class RssFeed(_Strict):
    """A published RSS feed (registry access "rss"); ``name`` is the source name."""

    name: str
    url: str
    country: str  # appended to locations, e.g. "Maroc"
    #: Employer campaign posts (one post, several roles): relevance is judged on the whole
    #: post, not just a job title.
    campaign: bool = False
    #: Where a plain feed puts the city: ``title`` ("Role | City", Jobsquare) or
    #: ``description`` ("City · Company …", Stage.fr).
    city_from: Literal["title", "description"] = "title"


class AggregatorsConfig(_Strict):
    adzuna: AdzunaConfig = Field(default_factory=AdzunaConfig)
    jooble: JoobleConfig = Field(default_factory=JoobleConfig)


class AppConfig(_Strict):
    """Top-level model for ``config/settings.yaml``."""

    geographies: Geographies
    matching: MatchingConfig
    discovery: DiscoveryConfig
    paths: Paths
    aggregators: AggregatorsConfig = Field(default_factory=AggregatorsConfig)
    rss_feeds: list[RssFeed] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# search_terms.yaml
# ---------------------------------------------------------------------------
class SearchTerms(BaseModel):
    ai_ml: list[str]
    backend: list[str]
    software_general: list[str]
    intern_markers: list[str]
    target_stack: list[str]


# ---------------------------------------------------------------------------
# target_companies.yaml  (entries carry optional, heterogeneous keys)
# ---------------------------------------------------------------------------
class TargetCompany(BaseModel):
    model_config = ConfigDict(extra="ignore")

    name: str
    domain: str | None = None
    verify: bool = False
    sb_profile: str | None = None
    why: str | None = None
    priority: Literal["high", "medium", "low"]
    known_stack: list[str] = Field(default_factory=list)


class TargetCompanies(BaseModel):
    companies: list[TargetCompany]


# ---------------------------------------------------------------------------
# employers.yaml — employer ATS boards polled by the discovery layer
# ---------------------------------------------------------------------------
class EmployerBoard(_Strict):
    slug: str
    name: str


class Employers(_Strict):
    """Boards per ATS; the slug is the employer's identifier in that ATS's public API."""

    greenhouse: list[EmployerBoard] = Field(default_factory=list)
    lever: list[EmployerBoard] = Field(default_factory=list)
    ashby: list[EmployerBoard] = Field(default_factory=list)
    smartrecruiters: list[EmployerBoard] = Field(default_factory=list)
    recruitee: list[EmployerBoard] = Field(default_factory=list)
    personio: list[EmployerBoard] = Field(default_factory=list)

    def boards(self, ats: str) -> list[tuple[str, str]]:
        return [(b.slug, b.name) for b in getattr(self, ats)]


# ---------------------------------------------------------------------------
# Bundle + loaders
# ---------------------------------------------------------------------------
class Config(BaseModel):
    """All validated YAML config, bundled."""

    app: AppConfig
    search_terms: SearchTerms
    target_companies: TargetCompanies
    employers: Employers = Field(default_factory=Employers)


def _load_yaml(path: Path) -> dict[str, Any]:
    if not path.exists():
        raise FileNotFoundError(f"Config file not found: {path}")
    with path.open("r", encoding="utf-8") as fh:
        data = yaml.safe_load(fh)
    if not isinstance(data, dict):
        raise ValueError(f"Expected a mapping at the top of {path}, got {type(data).__name__}")
    return data


def load_config(config_dir: Path = DEFAULT_CONFIG_DIR) -> Config:
    """Load and validate every ``config/*.yaml`` file into typed models."""
    return Config(
        app=AppConfig.model_validate(_load_yaml(config_dir / "settings.yaml")),
        search_terms=SearchTerms.model_validate(_load_yaml(config_dir / "search_terms.yaml")),
        target_companies=TargetCompanies.model_validate(
            _load_yaml(config_dir / "target_companies.yaml")
        ),
        employers=(
            Employers.model_validate(_load_yaml(config_dir / "employers.yaml"))
            if (config_dir / "employers.yaml").exists()
            else Employers()
        ),
    )


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Process-wide secrets/env settings (cached)."""
    return Settings()


@lru_cache(maxsize=1)
def get_config() -> Config:
    """Process-wide validated YAML config (cached)."""
    return load_config()


# ---------------------------------------------------------------------------
# candidate.yaml — the real, confirmed evidence message_gen/cv draw from (law #1)
# ---------------------------------------------------------------------------
class CandidateLanguage(BaseModel):
    name: str
    level: str


class CandidateProfile(BaseModel):
    model_config = ConfigDict(extra="ignore")

    name: str
    headline: str
    degree: str | None = None
    location: str | None = None
    email: str
    phone: str | None = None
    github: str | None = None
    linkedin: str | None = None
    languages: list[CandidateLanguage] = Field(default_factory=list)


class EvidenceItem(BaseModel):
    model_config = ConfigDict(extra="ignore")

    id: str
    title: str
    provenance: str | None = None
    repo: str | None = None
    summary: str
    metrics: list[str] = Field(default_factory=list)
    stack: list[str] = Field(default_factory=list)
    tags: list[str] = Field(default_factory=list)
    needs_confirmation: bool = False
    is_experience: bool = False


class CandidateConfig(BaseModel):
    profile: CandidateProfile
    skills: dict[str, list[str]] = Field(default_factory=dict)
    evidence: list[EvidenceItem]


def load_candidate(path: Path = DEFAULT_CONFIG_DIR / "candidate.yaml") -> CandidateConfig:
    """Load and validate ``config/candidate.yaml`` into a typed model."""
    return CandidateConfig.model_validate(_load_yaml(path))


@lru_cache(maxsize=1)
def get_candidate() -> CandidateConfig:
    """Process-wide validated candidate evidence (cached)."""
    return load_candidate()
