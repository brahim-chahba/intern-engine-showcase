"""Run discovery sources → normalize → idempotent upsert on ``job_url``.

1. **Registry check.** A source runs only if ``config/source_catalog.json`` allows
   automated access to it (see ``catalog.py``); blocked sources are recorded, not run.
2. **Fetch first.** Every allowed source is fetched before the database is touched. One
   source erroring never aborts the others (law #5).
3. **Change gate.** With ``gate_file``, the fetched set is fingerprinted. If it matches the
   last successful run, ingestion stops *without connecting to the database*, so a
   serverless Postgres (Neon) can stay asleep between real changes.
4. **Upsert** into ``jobs`` in one run, recorded on ``runs``.

The fetcher registry is injectable so tests use fixtures, not live calls.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from sqlalchemy.orm import Session, sessionmaker

from internship_engine.config import Config, get_config, get_settings
from internship_engine.discovery import (
    aggregators,
    ats,
    github_internships,
    indeed_mcp,
    jobspy_source,
    rekrute,
    rss,
    scrapers,
    wttj,
)
from internship_engine.discovery.base import (
    NormalizedPosting,
    PartialFetch,
    RawPosting,
    SourceNotConfigured,
    is_excluded_location,
    normalize,
)
from internship_engine.discovery.catalog import SourceCatalog, get_catalog
from internship_engine.log import get_logger
from internship_engine.warehouse.db import get_session_factory
from internship_engine.warehouse.repository import Repository

log = get_logger(__name__)

#: A source fetcher: (terms, geos) -> postings.
Fetcher = Callable[[list[str], list[str]], list[RawPosting]]


@dataclass
class IngestSummary:
    sources_run: int = 0
    sources_failed: int = 0
    sources_blocked: int = 0
    sources_skipped: int = 0  # nothing configured (no boards / no API key)
    sources_partial: int = 0  # some endpoints failed; what arrived is still stored
    jobs_seen: int = 0
    jobs_new: int = 0
    jobs_excluded: int = 0
    unchanged: bool = False
    errors: list[str] = field(default_factory=list)


def _all_terms(config: Config) -> list[str]:
    terms = config.search_terms
    return [*terms.ai_ml, *terms.backend, *terms.software_general]


def default_fetchers(config: Config) -> dict[str, Fetcher]:
    """Build the live fetcher registry. The source registry decides which may run."""
    discovery = config.app.discovery
    settings = get_settings()
    registry: dict[str, Fetcher] = {}

    for name in ats.ATS_NAMES:
        registry[name] = ats.fetcher_for(name, config.employers.boards(name))
    adzuna_cfg, jooble_cfg = config.app.aggregators.adzuna, config.app.aggregators.jooble
    registry["adzuna"] = lambda terms, geos: aggregators.fetch_adzuna(adzuna_cfg, settings)
    registry["jooble"] = lambda terms, geos: aggregators.fetch_jooble(jooble_cfg, settings)
    for feed in config.app.rss_feeds:
        registry[feed.name] = rss.fetcher_for(feed)

    # Scrapers: blocked by the source registry unless discovery.allow_scrapers is on.
    registry["stagiairesma"] = lambda terms, geos: scrapers.fetch_stagiairesma()
    registry["stagema"] = lambda terms, geos: scrapers.fetch_stagema()
    registry["hellowork"] = lambda terms, geos: scrapers.fetch_hellowork()

    def jobspy_fetcher(site: str) -> Fetcher:
        def _fetch(terms: list[str], geos: list[str]) -> list[RawPosting]:
            return jobspy_source.fetch(
                list(jobspy_source.TERMS),
                discovery.regions,
                site=site,
                results_wanted=discovery.results_wanted_per_term,
                hours_old=discovery.hours_old,
            )

        return _fetch

    for site in jobspy_source.SITES:
        registry[site] = jobspy_fetcher(site)
    indeed_jobspy = registry["indeed"]
    registry["indeed"] = lambda terms, geos: (
        indeed_mcp.fetch(terms, geos) or indeed_jobspy(terms, geos)
    )
    registry["wttj"] = lambda terms, geos: wttj.fetch(
        terms, geos, results_wanted=discovery.results_wanted_per_term
    )
    registry["rekrute"] = lambda terms, geos: rekrute.fetch(list(scrapers.QUERIES_FR), geos)
    registry["github"] = github_internships.fetch
    return registry


def fingerprint(postings: list[NormalizedPosting]) -> str:
    """Stable digest of what a source listed (URL + title + location per posting)."""
    lines = sorted(f"{p.job_url}\t{p.title}\t{p.location or ''}" for p in postings)
    return hashlib.sha256("\n".join(lines).encode("utf-8")).hexdigest()


def _read_gate(gate_file: Path | None) -> dict[str, str]:
    """Per-source digests from the last cycle (an old single-digest file reads as empty)."""
    if gate_file is None or not gate_file.exists():
        return {}
    try:
        data = json.loads(gate_file.read_text(encoding="utf-8"))
    except ValueError:
        return {}
    return {str(k): str(v) for k, v in data.items()} if isinstance(data, dict) else {}


def run_ingest(
    sources: list[str] | None = None,
    *,
    fetchers: dict[str, Fetcher] | None = None,
    session_factory: sessionmaker[Session] | None = None,
    catalog: SourceCatalog | None = None,
    gate_file: Path | None = None,
) -> IngestSummary:
    """Ingest postings from the configured (or given) sources into ``jobs``."""
    config = get_config()
    registry = fetchers if fetchers is not None else default_fetchers(config)
    allowed_by = catalog or get_catalog()
    wanted = sources if sources else config.app.discovery.sources
    terms = _all_terms(config)
    geos = config.app.geographies.cities
    exclude_kw = config.app.discovery.exclude_location_keywords
    summary = IngestSummary()

    # 1-2. registry check + fetch everything before touching the database
    normalized: list[tuple[str, NormalizedPosting]] = []
    complete: set[str] = set()  # sources fetched fully (not failed, not partial)
    for name in wanted:
        allowed, reason = allowed_by.check(name, allow_scrapers=config.app.discovery.allow_scrapers)
        if not allowed:
            summary.sources_blocked += 1
            summary.errors.append(f"blocked — {reason}")
            log.warning("source_blocked", source=name, reason=reason)
            continue
        fetcher = registry.get(name)
        if fetcher is None:
            summary.errors.append(f"{name}: unknown source")
            log.warning("unknown_source", source=name)
            continue
        try:
            postings = fetcher(terms, geos)
        except SourceNotConfigured as exc:
            summary.sources_skipped += 1
            log.info("source_not_configured", source=name, reason=str(exc))
            continue
        except PartialFetch as exc:
            summary.sources_run += 1
            summary.sources_partial += 1
            summary.errors.append(f"{name}: {exc}")
            log.warning("source_partial", source=name, error=str(exc)[:200])
            postings = exc.postings
        except Exception as exc:  # law #5: one source never aborts the run
            summary.sources_run += 1
            summary.sources_failed += 1
            summary.errors.append(f"{name}: {exc}")
            log.warning("source_failed", source=name, error=str(exc)[:200])
            continue
        else:
            summary.sources_run += 1
            complete.add(name)
        for raw in postings:
            if is_excluded_location(raw, exclude_kw):
                summary.jobs_excluded += 1
                continue
            try:
                normalized.append((name, normalize(raw, config.app.geographies)))
            except Exception as exc:  # one bad row never poisons the rest
                summary.errors.append(f"{name} row: {exc}")
        log.info("source_fetched", source=name, postings=len(postings))

    # Nothing fetched (every source failed — network down? — or was skipped/blocked):
    # nothing to store, so don't wake the database.
    if summary.sources_failed == summary.sources_run:
        if summary.sources_run:
            log.warning("ingest_all_sources_failed", sources=summary.sources_run)
        return summary

    # 3. change gate, per source: if every fully fetched source lists exactly what it listed
    # last time, leave the DB asleep. Failed and partial sources are ignored here, so one
    # persistently failing source (e.g. a feed that blocks datacenter IPs) cannot force a
    # DB cycle every 5 minutes; their data is stored on the next real change, and the full
    # tier (no gate) runs at least hourly.
    digests = {
        name: fingerprint([p for n, p in normalized if n == name]) for name in sorted(complete)
    }
    previous = _read_gate(gate_file)
    if (
        gate_file is not None
        and digests
        and all(previous.get(name) == digest for name, digest in digests.items())
    ):
        summary.unchanged = True
        summary.jobs_seen = len(normalized)
        log.info("ingest_unchanged", postings=len(normalized))
        return summary

    # 4. upsert
    factory = session_factory or get_session_factory()
    session = factory()
    try:
        repo = Repository(session)
        run = repo.start_run()
        session.commit()
        try:
            for name, posting in normalized:
                try:
                    _, created = repo.upsert_job(posting)
                    summary.jobs_seen += 1
                    summary.jobs_new += int(created)
                except Exception as exc:  # one bad row never poisons the rest
                    summary.errors.append(f"{name} row: {exc}")
                    log.warning("row_upsert_failed", source=name, error=str(exc)[:200])
            repo.finish_run(
                run,
                status="success",
                jobs_scraped=summary.jobs_seen,
                jobs_new=summary.jobs_new,
                error="; ".join(summary.errors)[:2000] if summary.errors else None,
            )
            session.commit()
        except Exception as exc:
            session.rollback()
            repo.finish_run(run, status="failed", error=str(exc)[:2000])
            session.commit()
            raise
    finally:
        session.close()

    # Remember what each fully fetched source listed; failed/partial sources keep their old
    # digest, so an outage can never hide later changes behind a stale fingerprint.
    if gate_file is not None and digests:
        gate_file.parent.mkdir(parents=True, exist_ok=True)
        gate_file.write_text(json.dumps({**previous, **digests}, sort_keys=True), encoding="utf-8")
    log.info("ingest_complete", **{k: v for k, v in vars(summary).items() if k != "errors"})
    return summary
