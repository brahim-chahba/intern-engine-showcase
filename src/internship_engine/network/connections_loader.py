"""Parse the user's LinkedIn ``Connections.csv`` export into ``connections`` rows.

Input is the user's OFFICIAL data export only — never scraping or automated login
(law #3). LinkedIn prefixes the export with a couple of "Notes:" lines before the real
header, so the parser skips to the header row. Idempotent: re-loading the same export
updates rows (keyed on name + company) rather than duplicating.
"""

from __future__ import annotations

import csv
from datetime import datetime
from pathlib import Path

from pydantic import BaseModel

from internship_engine.log import get_logger
from internship_engine.warehouse.models import Connection
from internship_engine.warehouse.repository import Repository

log = get_logger(__name__)

_REQUIRED = {"First Name", "Last Name"}


class ConnectionRecord(BaseModel):
    full_name: str
    current_company: str | None = None
    current_title: str | None = None
    email: str | None = None
    connected_on: str | None = None


def _find_header(lines: list[str]) -> int:
    """LinkedIn exports start with 'Notes:' preamble lines; find the real header row."""
    for i, line in enumerate(lines):
        if "First Name" in line and "Last Name" in line:
            return i
    raise ValueError("Connections.csv has no recognizable header (First Name / Last Name).")


def parse_connections_csv(text: str) -> list[ConnectionRecord]:
    """Parse a LinkedIn Connections.csv export into typed records."""
    lines = text.splitlines()
    start = _find_header(lines)
    reader = csv.DictReader(lines[start:])
    if not reader.fieldnames or not _REQUIRED.issubset(set(reader.fieldnames)):
        raise ValueError("Connections.csv header missing First Name / Last Name columns.")
    records: list[ConnectionRecord] = []
    for row in reader:
        first = (row.get("First Name") or "").strip()
        last = (row.get("Last Name") or "").strip()
        full = f"{first} {last}".strip()
        if not full:
            continue
        records.append(
            ConnectionRecord(
                full_name=full,
                current_company=(row.get("Company") or "").strip() or None,
                current_title=(row.get("Position") or "").strip() or None,
                email=(row.get("Email Address") or "").strip() or None,
                connected_on=(row.get("Connected On") or "").strip() or None,
            )
        )
    return records


def _parse_date(value: str | None) -> datetime | None:
    if not value:
        return None
    for fmt in ("%d %b %Y", "%d/%m/%Y", "%Y-%m-%d"):
        try:
            return datetime.strptime(value, fmt)
        except ValueError:
            continue
    return None


def upsert_connection(repo: Repository, record: ConnectionRecord) -> Connection:
    """Insert or update a connection keyed on (full_name, current_company)."""
    from sqlalchemy import select

    existing = repo.session.execute(
        select(Connection).where(
            Connection.full_name == record.full_name,
            Connection.current_company == record.current_company,
        )
    ).scalar_one_or_none()
    connection = existing or Connection(full_name=record.full_name)
    if existing is None:
        repo.session.add(connection)
    connection.current_company = record.current_company
    connection.current_title = record.current_title
    connection.email = record.email
    parsed = _parse_date(record.connected_on)
    if parsed is not None:
        connection.connected_on = parsed.date()
    repo.session.flush()
    return connection


def load_connections(csv_path: Path, *, session_factory: object = None) -> int:
    """Load a LinkedIn Connections.csv export into the warehouse. Returns rows loaded."""
    from internship_engine.warehouse.db import get_session_factory, session_scope

    if not csv_path.exists():
        raise FileNotFoundError(f"Connections export not found: {csv_path}")
    from internship_engine.config import get_config
    from internship_engine.network.referral_ranker import rank_referrers

    factory = session_factory or get_session_factory()
    records = parse_connections_csv(csv_path.read_text(encoding="utf-8-sig"))
    targets = {c.name for c in get_config().target_companies.companies}
    count = 0
    with session_scope(factory) as session:  # type: ignore[arg-type]
        repo = Repository(session)
        for record in records:
            upsert_connection(repo, record)
            count += 1
        # Populate referral_score + suggested_ask so the digest can rank referrers.
        rank_referrers(repo, targets)
    log.info("connections_loaded", count=count)
    return count
