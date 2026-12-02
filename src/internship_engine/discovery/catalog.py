"""Source rights registry: ``config/source_catalog.json`` decides what may be automated.

The catalog (149 researched source seeds) records each source's access mode. Discovery
runs an adapter only when it maps to a catalog entry whose access mode permits automated
collection (documented API, public ATS interface, or RSS). Everything else (LinkedIn,
Indeed, discovery-only portals such as ReKrute or Welcome to the Jungle, and sources
missing from the catalog) is blocked: those stay manual search destinations or alerts.
"""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path

from pydantic import BaseModel, ConfigDict

from internship_engine.config import DEFAULT_CONFIG_DIR

AUTOMATABLE_ACCESS = frozenset({"official_api", "public_ats", "rss"})

#: Scraper adapters: run only with ``discovery.allow_scrapers`` (the user's opt-in).
SCRAPER_ADAPTERS = frozenset(
    {"rekrute", "stagiairesma", "stagema", "hellowork", "indeed", "glassdoor", "linkedin"}
)

#: Adapter name (as used in ``settings.yaml`` / ``scrape --source``) -> catalog id.
ADAPTER_CATALOG_IDS: dict[str, str] = {
    "greenhouse": "greenhouse-job-board-api",
    "lever": "lever-postings-api",
    "ashby": "ashby-public-job-posting-api",
    "smartrecruiters": "smartrecruiters-posting-api",
    "recruitee": "recruitee-careers-site-api",
    "personio": "personio-xml-job-feed",
    "adzuna": "adzuna-api",
    "jooble": "jooble-rest-api",
    "dreamjob": "dreamjob-stages",
    "jobsquare": "jobsquarema",
    "stagefr": "stagefr",
    "indeed": "indeed",
    "linkedin": "linkedin-jobs",
    "rekrute": "rekrute-stage-pfe",
    "wttj": "welcome-to-the-jungle-stages",
    "stagiairesma": "stagiairesma",
    "stagema": "stagema",
    "hellowork": "hellowork-data-ai-stages",
}


class CatalogSource(BaseModel):
    model_config = ConfigDict(extra="ignore")

    id: str
    name: str
    url: str
    countries: list[str]
    category: str
    priority: int
    access_method: str
    automated_reuse_status: str | None = None
    notes: str | None = None
    evidence_url: str | None = None

    @property
    def automatable(self) -> bool:
        return self.access_method in AUTOMATABLE_ACCESS


class SourceCatalog(BaseModel):
    model_config = ConfigDict(extra="ignore")

    catalog_version: str
    sources: list[CatalogSource]

    def get(self, source_id: str) -> CatalogSource | None:
        return next((s for s in self.sources if s.id == source_id), None)

    def check(self, adapter: str, *, allow_scrapers: bool = False) -> tuple[bool, str]:
        """Whether ``adapter`` may run automatically, and why."""
        if allow_scrapers and adapter in SCRAPER_ADAPTERS:
            return True, f"{adapter}: scraper (allow_scrapers opt-in)"
        catalog_id = ADAPTER_CATALOG_IDS.get(adapter)
        entry = self.get(catalog_id) if catalog_id else None
        if entry is None:
            return False, f"{adapter}: not in the source registry"
        if not entry.automatable:
            return False, f"{adapter}: registry access is {entry.access_method!r} (manual only)"
        return True, f"{adapter}: {entry.access_method}"


def load_catalog(path: Path = DEFAULT_CONFIG_DIR / "source_catalog.json") -> SourceCatalog:
    return SourceCatalog.model_validate(json.loads(path.read_text(encoding="utf-8")))


@lru_cache(maxsize=1)
def get_catalog() -> SourceCatalog:
    return load_catalog()
