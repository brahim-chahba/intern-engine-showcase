"""Typer CLI for discovery, ranking, candidate alerts, and application tools."""

from __future__ import annotations

from pathlib import Path
from typing import Annotated

import typer

from internship_engine.cv.tailor import run_tailor
from internship_engine.digest.morning_digest import build_digest
from internship_engine.discovery.ingest import run_ingest
from internship_engine.log import configure_logging
from internship_engine.matching.embedder import HashingEmbedder
from internship_engine.matching.rank import run_rank
from internship_engine.network.connections_loader import load_connections
from internship_engine.notify.run import run_notify

app = typer.Typer(
    name="internship-engine",
    help="Discover internships fast, rank them, and alert the candidate.",
    no_args_is_help=True,
    add_completion=False,
    # Standard tracebacks: Rich's Windows console writer chokes on non-cp1252 glyphs
    # in rendered source lines. Plain tracebacks are portable and good enough here.
    pretty_exceptions_enable=False,
)


@app.callback()
def _main() -> None:
    """Configure logging before any command runs (level from ``LOG_LEVEL``)."""
    from internship_engine.config import get_settings

    configure_logging(get_settings().log_level)


#: ``scrape --gate`` exit code meaning "nothing changed since the last run" (DB untouched).
UNCHANGED_EXIT = 3
#: ``scrape`` exit code meaning "every source failed" (e.g. network down; DB untouched).
ALL_FAILED_EXIT = 4


@app.command()
def scrape(
    source: Annotated[
        list[str] | None,
        typer.Option(help="Limit to these sources; default = all configured."),
    ] = None,
    gate: Annotated[
        Path | None,
        typer.Option(
            help="Fingerprint file: exit 3 without touching the database if nothing changed."
        ),
    ] = None,
) -> None:
    """Ingest postings from the allowed sources, dedupe, and upsert into ``jobs``."""
    summary = run_ingest(source, gate_file=gate)
    if summary.unchanged:
        typer.echo(f"Unchanged since last run ({summary.jobs_seen} postings); database untouched.")
        raise typer.Exit(UNCHANGED_EXIT)
    typer.echo(
        f"Sources run: {summary.sources_run} (failed: {summary.sources_failed}, "
        f"blocked: {summary.sources_blocked}) | jobs seen: {summary.jobs_seen} | "
        f"new: {summary.jobs_new}"
    )
    for error in summary.errors[:10]:
        typer.echo(f"  - {error}")
    if summary.sources_run and summary.sources_failed == summary.sources_run:
        raise typer.Exit(ALL_FAILED_EXIT)


@app.command()
def sources(
    country: Annotated[
        str | None, typer.Option(help="Only sources covering this country code (e.g. MA).")
    ] = None,
    automatable: Annotated[
        bool, typer.Option(help="Only sources whose access allows automated collection.")
    ] = False,
) -> None:
    """List the source registry (config/source_catalog.json) and what may be automated."""
    from internship_engine.discovery.catalog import ADAPTER_CATALOG_IDS, get_catalog

    catalog = get_catalog()
    adapters = {v: k for k, v in ADAPTER_CATALOG_IDS.items()}
    rows = [
        s
        for s in sorted(catalog.sources, key=lambda s: (s.priority, s.id))
        if (not country or country.upper() in s.countries or "GLOBAL" in s.countries)
        and (not automatable or s.automatable)
    ]
    typer.echo(f"Source registry {catalog.catalog_version}: {len(rows)} of {len(catalog.sources)}")
    for s in rows:
        flag = "auto" if s.automatable else "manual"
        adapter = f"  [adapter: {adapters[s.id]}]" if s.id in adapters else ""
        countries = ",".join(s.countries)[:24]
        typer.echo(
            f"  P{s.priority} {flag:<6} {s.access_method:<16} {s.id:<34} {countries}{adapter}"
        )


@app.command()
def rank(
    shortlist_size: Annotated[
        int | None,
        typer.Option(help="Override the shortlist size from settings.yaml."),
    ] = None,
    fast: Annotated[
        bool,
        typer.Option(help="Use fast local keyword vectors instead of the ML model."),
    ] = False,
    min_score: Annotated[
        float | None,
        typer.Option(help="Override the configured score threshold (0-100)."),
    ] = None,
    only_unscored: Annotated[
        bool,
        typer.Option(help="Score only newly ingested jobs; ideal for frequent alerts."),
    ] = False,
) -> None:
    """Score jobs and print the matches that clear the threshold."""
    embedder = HashingEmbedder(dim=512, name="hashing-fast") if fast else None
    shortlist = run_rank(
        shortlist_size,
        min_score=min_score,
        only_unscored=only_unscored,
        embedder=embedder,
    )
    if not shortlist:
        typer.echo("No jobs cleared the score threshold. Run `scrape` first, or lower it.")
        return
    typer.echo(f"Top {len(shortlist)} matches:")
    for i, job in enumerate(shortlist, start=1):
        where = "remote" if job.is_remote else (job.city or "?")
        company = job.company or "?"
        cv = f"  [CV: {job.cv_variant}]" if job.cv_variant else ""
        typer.echo(f"{i:>2}. [{job.score:5.1f}] {job.title}  ({company} - {where}){cv}")


@app.command()
def tailor(
    job: Annotated[int, typer.Option(help="Job id to tailor the CV for.")],
) -> None:
    """Tailor the job's best-matching CV variant for a job (via offermaxing)."""
    run_tailor(job)


@app.command()
def digest(
    output: Annotated[
        Path | None,
        typer.Option(help="Where to write the digest; default = configured exports dir."),
    ] = None,
) -> None:
    """Render today's shortlist, referrers, and active applications."""
    from datetime import UTC, datetime

    from internship_engine.config import REPO_ROOT, get_config

    target = output or (
        REPO_ROOT
        / get_config().app.paths.exports_dir
        / f"digest_{datetime.now(UTC).date().isoformat()}.md"
    )
    build_digest(target)
    typer.echo(f"Digest written to {target}")


@app.command()
def openings(
    output: Annotated[
        Path | None,
        typer.Option(help="Where to write the report; default = exports dir."),
    ] = None,
    min_score: Annotated[float, typer.Option(help="Hide matches below this score.")] = 0.0,
) -> None:
    """Report every open tech internship you can apply to (eligible first), with its CV."""
    from datetime import UTC, datetime

    from internship_engine.config import REPO_ROOT, get_config
    from internship_engine.digest.morning_digest import build_openings

    target = output or (
        REPO_ROOT
        / get_config().app.paths.exports_dir
        / f"openings_{datetime.now(UTC).date().isoformat()}.md"
    )
    _, count = build_openings(target, min_score=min_score)
    typer.echo(f"{count} open internships written to {target}")


@app.command()
def notify(
    since_minutes: Annotated[
        int,
        typer.Option(
            help="Alert on undelivered roles first seen within this many minutes; "
            "also how long a failed delivery keeps retrying."
        ),
    ] = 360,
    min_score: Annotated[
        float | None,
        typer.Option(help="Override the configured score threshold (0-100)."),
    ] = None,
    dry_run: Annotated[
        bool, typer.Option(help="Build the alert and print it, but don't send.")
    ] = False,
    baseline: Annotated[
        bool,
        typer.Option(help="Mark matching roles as already notified without sending (first run)."),
    ] = False,
    limit: Annotated[
        int, typer.Option(help="Most roles per alert (best-scored first among the newest).")
    ] = 10,
    print_chat_id: Annotated[
        bool, typer.Option(help="Print your Telegram chat id (DM the bot first), then exit.")
    ] = False,
) -> None:
    """Push freshly discovered high-fit roles to Discord or Telegram."""
    if print_chat_id:
        from internship_engine.config import get_settings
        from internship_engine.notify.telegram import discover_chat_id

        chat_id = discover_chat_id(get_settings().telegram_bot_token or "")
        typer.echo(
            f"Your TELEGRAM_CHAT_ID is: {chat_id}"
            if chat_id
            else "No messages found — send your bot a message first, then re-run."
        )
        return

    alert = run_notify(
        since_minutes=since_minutes,
        min_score=min_score,
        dry_run=dry_run,
        baseline=baseline,
        limit=limit,
    )
    if alert is None:
        typer.echo("No new high-fit roles in the window — nothing to send.")
    elif baseline:
        typer.echo(f"Baseline: marked {alert.count} existing role(s) as notified (none sent).")
    elif dry_run:
        typer.echo(f"[dry run] would alert on {alert.count} role(s):")
        for item in alert.items:
            typer.echo(f"  {item.score:5.1f}  {item.title}  ({item.company} - {item.where})")
    else:
        typer.echo(f"Alert sent: {alert.count} new high-fit role(s).")


@app.command(name="init-db")
def init_db_cmd() -> None:
    """Apply the warehouse schema to the configured DATABASE_URL (idempotent)."""
    from internship_engine.config import REPO_ROOT
    from internship_engine.warehouse.db import get_engine

    sql = (REPO_ROOT / "sql" / "init_schema.sql").read_text(encoding="utf-8")
    with get_engine().begin() as conn:
        conn.exec_driver_sql(sql)
    typer.echo("Warehouse schema applied (idempotent).")


@app.command()
def serve(
    host: Annotated[
        str,
        typer.Option(help="Bind address. Default localhost; use 0.0.0.0 to reach it from a phone."),
    ] = "127.0.0.1",
    port: Annotated[int, typer.Option(help="Port to listen on.")] = 8000,
) -> None:
    """Serve the read-only control panel (warehouse dashboard). Never sends."""
    # Lazy import: the web extra (fastapi/uvicorn) is only needed here.
    import uvicorn

    from internship_engine.web.app import create_app

    typer.echo(f"Control panel on http://{host}:{port}  (Ctrl+C to stop)")
    uvicorn.run(create_app(), host=host, port=port, log_level="info")


@app.command(name="load-connections")
def load_connections_cmd(
    csv: Annotated[Path, typer.Option(help="Path to the LinkedIn Connections.csv export.")],
) -> None:
    """Load a LinkedIn Connections.csv export into the warehouse."""
    count = load_connections(csv)
    typer.echo(f"Loaded {count} connections.")


if __name__ == "__main__":  # pragma: no cover
    app()
