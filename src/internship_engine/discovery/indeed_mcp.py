"""Indeed via the official connector/API (preferred over HTML scraping — spec §6).

Indeed's official APIs (publisher / partner program) require an approved key. When
``INDEED_API_KEY`` is unset this source logs and returns ``[]`` — Indeed coverage then
comes from the jobspy ``indeed`` site (no login involved), keeping the run honest and
ToS-aware rather than pretending to an integration we don't have.
"""

from __future__ import annotations

from internship_engine.config import get_settings
from internship_engine.discovery.base import RawPosting
from internship_engine.log import get_logger

log = get_logger(__name__)


def fetch(terms: list[str], geos: list[str]) -> list[RawPosting]:
    """Fetch via the official Indeed API when configured; otherwise return []."""
    settings = get_settings()
    if not settings.indeed_api_key:
        log.info("indeed_api_not_configured", fallback="jobspy indeed site")
        return []
    # The partner API integration lands when the user has an approved key to test
    # against; building it blind would be unverifiable (CLAUDE.md §7: verify, don't
    # assume). jobspy's indeed site carries coverage meanwhile.
    log.warning("indeed_api_key_set_but_connector_not_implemented", fallback="jobspy")
    return []
