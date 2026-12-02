"""Mark connections as alumni from a user-provided alumni list (CSV / manual).

Input is user-provided files only — no scraping (law #3). The alumni file is a simple
CSV with a ``Full Name`` (or ``Name``) column; matching connections get ``is_alumni``
set, which the referral ranker boosts. Unmatched names are logged, not invented.
"""

from __future__ import annotations

import csv
from pathlib import Path

from sqlalchemy import select

from internship_engine.log import get_logger
from internship_engine.warehouse.models import Connection
from internship_engine.warehouse.repository import Repository

log = get_logger(__name__)


def parse_alumni_names(text: str) -> list[str]:
    """Extract alumni full names from a CSV with a Name / Full Name column."""
    reader = csv.DictReader(text.splitlines())
    if not reader.fieldnames:
        return []
    name_col = next(
        (c for c in reader.fieldnames if c.strip().lower() in ("full name", "name")), None
    )
    if name_col is None:
        raise ValueError("Alumni CSV needs a 'Name' or 'Full Name' column.")
    names: list[str] = []
    for row in reader:
        name = (row.get(name_col) or "").strip()
        if name:
            names.append(name)
    return names


def mark_alumni(repo: Repository, names: list[str]) -> int:
    """Set ``is_alumni`` on connections whose full_name matches. Returns matched count."""
    matched = 0
    for name in names:
        rows = list(
            repo.session.execute(select(Connection).where(Connection.full_name == name)).scalars()
        )
        if not rows:
            log.info("alumni_unmatched", name=name)
            continue
        for connection in rows:
            connection.is_alumni = True
            matched += 1
    repo.session.flush()
    return matched


def load_alumni(csv_path: Path, *, session_factory: object = None) -> int:
    """Load an alumni list and flag matching connections. Returns matched count."""
    from internship_engine.warehouse.db import get_session_factory, session_scope

    if not csv_path.exists():
        raise FileNotFoundError(f"Alumni list not found: {csv_path}")
    factory = session_factory or get_session_factory()
    names = parse_alumni_names(csv_path.read_text(encoding="utf-8-sig"))
    with session_scope(factory) as session:  # type: ignore[arg-type]
        return mark_alumni(Repository(session), names)
