"""Notify layer: channel backends (Discord/Telegram, mocked), the channel factory,
and the fresh-roles alert built from the warehouse."""

from __future__ import annotations

import json
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import httpx
import pytest
from sqlalchemy import Engine

from internship_engine.config import Settings
from internship_engine.notify.base import AlertItem, FreshAlert, NotifyConfigError
from internship_engine.notify.discord import DiscordError, DiscordNotifier
from internship_engine.notify.run import build_fresh_alert, build_notifier, run_notify
from internship_engine.notify.telegram import (
    TelegramError,
    TelegramNotifier,
    discover_chat_id,
)
from internship_engine.warehouse.db import make_session_factory, session_scope
from internship_engine.warehouse.models import Job

Handler = Callable[[httpx.Request], httpx.Response]

_SAMPLE = FreshAlert(
    since_minutes=35,
    items=[
        AlertItem(
            score=88.0,
            title="ML Engineering Intern",
            company="InstaDeep",
            where="remote",
            url="https://x.test/ml",
        )
    ],
)


def _discord(handler: Handler) -> DiscordNotifier:
    client = httpx.Client(transport=httpx.MockTransport(handler))
    return DiscordNotifier("https://discord.test/webhook/abc", client=client)


def _telegram(handler: Handler) -> TelegramNotifier:
    client = httpx.Client(
        transport=httpx.MockTransport(handler), base_url="https://api.telegram.org"
    )
    return TelegramNotifier("tok", "123", client=client)


# --- Discord backend (no DB, no network) ---------------------------------------


def test_discord_send_alert_posts_content() -> None:
    seen: dict[str, object] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        seen["body"] = json.loads(request.content)
        return httpx.Response(204)

    _discord(handler).send_alert(_SAMPLE)
    assert "discord.test/webhook" in str(seen["url"])
    body = seen["body"]
    assert isinstance(body, dict)
    assert "ML Engineering Intern" in body["content"]
    assert "InstaDeep" in body["content"]


def test_discord_splits_large_alert_without_dropping_roles() -> None:
    messages: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        messages.append(str(body["content"]))
        return httpx.Response(204)

    items = [
        AlertItem(
            score=80.0 + i,
            title=f"ML Engineering Intern {i} " + "x" * 220,
            company="InstaDeep",
            where="remote",
            url=f"https://example.test/jobs/{i}",
        )
        for i in range(10)
    ]
    _discord(handler).send_alert(FreshAlert(since_minutes=15, items=items))

    assert len(messages) > 1
    assert all(len(message) <= 1900 for message in messages)
    joined = "\n".join(messages)
    assert all(f"Intern {i}" in joined for i in range(10))


def test_discord_retries_transient_then_succeeds() -> None:
    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        return httpx.Response(429 if calls["n"] == 1 else 204)

    _discord(handler).send("hi")
    assert calls["n"] == 2  # one retry


def test_discord_raises_on_client_error() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(404, text="no such webhook")

    with pytest.raises(DiscordError):
        _discord(handler).send("x")


def test_discord_missing_url_raises() -> None:
    with pytest.raises(DiscordError):
        DiscordNotifier("")


# --- Telegram backend ----------------------------------------------------------


def test_telegram_send_alert_posts_html() -> None:
    seen: dict[str, object] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["path"] = request.url.path
        seen["body"] = json.loads(request.content)
        return httpx.Response(200, json={"ok": True})

    _telegram(handler).send_alert(_SAMPLE)
    assert seen["path"] == "/bottok/sendMessage"
    body = seen["body"]
    assert isinstance(body, dict)
    assert "ML Engineering Intern" in body["text"]
    assert body["parse_mode"] == "HTML"


def test_telegram_retries_transient_then_succeeds() -> None:
    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        return httpx.Response(429 if calls["n"] == 1 else 200, json={"ok": True})

    _telegram(handler).send("hi")
    assert calls["n"] == 2


def test_telegram_raises_on_client_error() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(400, json={"ok": False})

    with pytest.raises(TelegramError):
        _telegram(handler).send("x")


def test_telegram_missing_credentials_raise() -> None:
    with pytest.raises(TelegramError):
        TelegramNotifier("", "")


def test_discover_chat_id_returns_latest() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200, json={"ok": True, "result": [{"message": {"chat": {"id": 99887766}}}]}
        )

    client = httpx.Client(
        transport=httpx.MockTransport(handler), base_url="https://api.telegram.org"
    )
    assert discover_chat_id("tok", client=client) == "99887766"


# --- Channel factory -----------------------------------------------------------


def test_build_notifier_prefers_discord() -> None:
    settings = Settings(
        discord_webhook_url="https://d/webhook", telegram_bot_token="t", telegram_chat_id="1"
    )
    assert isinstance(build_notifier(settings), DiscordNotifier)


def test_build_notifier_falls_back_to_telegram() -> None:
    settings = Settings(discord_webhook_url=None, telegram_bot_token="t", telegram_chat_id="1")
    assert isinstance(build_notifier(settings), TelegramNotifier)


def test_build_notifier_raises_when_unconfigured() -> None:
    settings = Settings(discord_webhook_url=None, telegram_bot_token=None, telegram_chat_id=None)
    with pytest.raises(NotifyConfigError):
        build_notifier(settings)


# --- Fresh-roles alert (needs Postgres) ----------------------------------------


def _apply(engine: Engine, sql: str) -> None:
    with engine.begin() as conn:
        conn.exec_driver_sql(sql)


def _seed_jobs(engine: Engine) -> None:
    factory = make_session_factory(engine)
    now = datetime.now(UTC)
    with session_scope(factory) as session:
        session.add(
            Job(
                source="indeed",
                job_url="https://example.test/fresh-fit",
                title="Fresh High Fit",
                match_score=Decimal("80.00"),
                status="shortlisted",
            )  # first_seen defaults to now() -> inside the window
        )
        session.add(
            Job(
                source="indeed",
                job_url="https://example.test/stale-fit",
                title="Stale High Fit",
                match_score=Decimal("85.00"),
                status="shortlisted",
                first_seen=now - timedelta(hours=2),
            )
        )
        session.add(
            Job(
                source="indeed",
                job_url="https://example.test/fresh-weak",
                title="Fresh Low Fit",
                match_score=Decimal("40.00"),
                status="new",
            )
        )


def test_build_fresh_alert_only_fresh_high_fit(pg_engine: Engine, init_sql: str) -> None:
    _apply(pg_engine, init_sql)
    _seed_jobs(pg_engine)
    factory = make_session_factory(pg_engine)
    session = factory()
    try:
        alert = build_fresh_alert(session, since_minutes=35)
        lower_threshold_alert = build_fresh_alert(session, since_minutes=35, min_score=40)
    finally:
        session.close()

    assert alert is not None
    assert alert.count == 1
    assert lower_threshold_alert is not None and lower_threshold_alert.count == 2
    titles = [item.title for item in alert.items]
    assert "Fresh High Fit" in titles
    assert "Stale High Fit" not in titles  # outside the recency window
    assert "Fresh Low Fit" not in titles  # below the score threshold


def test_run_notify_sends_when_fresh(pg_engine: Engine, init_sql: str) -> None:
    _apply(pg_engine, init_sql)
    _seed_jobs(pg_engine)
    factory = make_session_factory(pg_engine)

    captured: dict[str, object] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["body"] = json.loads(request.content)
        return httpx.Response(204)

    alert = run_notify(since_minutes=35, session_factory=factory, notifier=_discord(handler))
    assert alert is not None and alert.count == 1
    body = captured["body"]
    assert isinstance(body, dict)
    assert "Fresh High Fit" in body["content"]

    assert run_notify(since_minutes=35, session_factory=factory, notifier=_discord(handler)) is None
    with session_scope(factory) as session:
        delivered = session.get(Job, alert.items[0].job_id)
        assert delivered is not None and delivered.notified_at is not None


def test_run_notify_silent_when_nothing_fresh(pg_engine: Engine, init_sql: str) -> None:
    _apply(pg_engine, init_sql)  # empty warehouse
    factory = make_session_factory(pg_engine)

    def handler(request: httpx.Request) -> httpx.Response:  # pragma: no cover - must not run
        raise AssertionError("should not send when there is nothing fresh")

    alert = run_notify(since_minutes=35, session_factory=factory, notifier=_discord(handler))
    assert alert is None


def test_run_notify_dry_run_does_not_send(pg_engine: Engine, init_sql: str) -> None:
    _apply(pg_engine, init_sql)
    _seed_jobs(pg_engine)
    factory = make_session_factory(pg_engine)

    def handler(request: httpx.Request) -> httpx.Response:  # pragma: no cover - must not run
        raise AssertionError("dry run must not send")

    alert = run_notify(
        since_minutes=35, dry_run=True, session_factory=factory, notifier=_discord(handler)
    )
    assert alert is not None and alert.count == 1


def test_alert_shows_cv_variant() -> None:
    item = AlertItem(
        score=70.0, title="T", company="C", where="remote", url="https://x", cv="ai_ml"
    )
    sent: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        sent.append(json.loads(request.content)["content"])
        return httpx.Response(204)

    _discord(handler).send_alert(FreshAlert(since_minutes=5, items=[item]))
    assert "CV: ai_ml" in sent[0]


def test_run_notify_failure_leaves_jobs_eligible_for_retry(
    pg_engine: Engine, init_sql: str
) -> None:
    _apply(pg_engine, init_sql)
    _seed_jobs(pg_engine)
    factory = make_session_factory(pg_engine)

    def down(request: httpx.Request) -> httpx.Response:
        return httpx.Response(404, text="unknown webhook")

    with pytest.raises(DiscordError):
        run_notify(since_minutes=35, session_factory=factory, notifier=_discord(down))

    def ok(request: httpx.Request) -> httpx.Response:
        return httpx.Response(204)

    retried = run_notify(since_minutes=35, session_factory=factory, notifier=_discord(ok))
    assert retried is not None and retried.count == 1


def test_run_notify_baseline_marks_without_sending(pg_engine: Engine, init_sql: str) -> None:
    _apply(pg_engine, init_sql)
    _seed_jobs(pg_engine)
    factory = make_session_factory(pg_engine)

    def handler(request: httpx.Request) -> httpx.Response:  # pragma: no cover - must not run
        raise AssertionError("baseline must not send")

    marked = run_notify(
        since_minutes=600, baseline=True, session_factory=factory, notifier=_discord(handler)
    )
    assert marked is not None and marked.count == 2  # both fresh+stale high-fit roles
    assert (
        run_notify(since_minutes=600, session_factory=factory, notifier=_discord(handler)) is None
    )


def test_concurrent_pollers_never_double_send(pg_engine: Engine, init_sql: str) -> None:
    _apply(pg_engine, init_sql)
    _seed_jobs(pg_engine)
    factory = make_session_factory(pg_engine)

    def handler(request: httpx.Request) -> httpx.Response:  # pragma: no cover - must not run
        raise AssertionError("claimed rows must be skipped")

    holder = factory()  # poller A: has claimed the fresh row and is still sending
    try:
        claimed = build_fresh_alert(holder, since_minutes=35, claim=True)
        assert claimed is not None and claimed.count == 1
        # poller B runs meanwhile: the claimed row is skipped, so nothing is sent twice
        assert (
            run_notify(since_minutes=35, session_factory=factory, notifier=_discord(handler))
            is None
        )
    finally:
        holder.rollback()  # A's send failed: claim released, row eligible again
        holder.close()

    def ok(request: httpx.Request) -> httpx.Response:
        return httpx.Response(204)

    retried = run_notify(since_minutes=35, session_factory=factory, notifier=_discord(ok))
    assert retried is not None and retried.count == 1


def test_notify_skips_ineligible_and_merges_cross_source_copies(
    pg_engine: Engine, init_sql: str
) -> None:
    _apply(pg_engine, init_sql)
    factory = make_session_factory(pg_engine)
    with session_scope(factory) as session:
        common = {"status": "shortlisted", "company": "Sopra Steria", "country": "FR"}
        session.add_all(
            [
                Job(
                    source="smartrecruiters",
                    job_url="https://sr/1",
                    title="Stage PFE - Data IA",
                    match_score=Decimal("70"),
                    internship_type="pfe",
                    eligibility="possibly_eligible",
                    **common,
                ),
                Job(
                    source="adzuna",
                    job_url="https://adz/9",
                    title="Stage PFE \u2013 Data IA",  # aggregator copy: different dash
                    match_score=Decimal("60"),
                    internship_type="pfe",
                    eligibility="possibly_eligible",
                    **common,
                ),
                Job(
                    source="greenhouse",
                    job_url="https://gh/2",
                    title="Data Intern (NYC)",
                    match_score=Decimal("90"),
                    status="shortlisted",
                    country="OTHER",
                    internship_type="internship",
                    eligibility="ineligible",
                ),
            ]
        )
    sent: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        sent.append(json.loads(request.content)["content"])
        return httpx.Response(204)

    alert = run_notify(
        since_minutes=60, min_score=20, session_factory=factory, notifier=_discord(handler)
    )
    assert alert is not None and alert.count == 1  # one role, two sources; NYC skipped
    assert alert.items[0].url == "https://sr/1"  # best-scored copy kept
    assert "PFE · FR: needs convention de stage + visa" in sent[0]
    with session_scope(factory) as session:
        marked = {j.job_url: j.notified_at is not None for j in session.query(Job).all()}
    assert marked == {"https://sr/1": True, "https://adz/9": True, "https://gh/2": False}


def test_alerts_put_priority_countries_first(pg_engine: Engine, init_sql: str) -> None:
    _apply(pg_engine, init_sql)
    factory = make_session_factory(pg_engine)
    with session_scope(factory) as session:
        for url, country, score in [
            ("https://j/ch", "CH", "95"),
            ("https://j/fr", "FR", "60"),
            ("https://j/ma", "MA", "40"),
            ("https://j/nl", "NL", "50"),
        ]:
            session.add(
                Job(
                    source="jooble",
                    job_url=url,
                    title=f"Data Intern {country}",
                    company=f"Co {country}",
                    country=country,
                    match_score=Decimal(score),
                    status="new",
                    eligibility="possibly_eligible",
                )
            )
    with session_scope(factory) as session:
        alert = build_fresh_alert(session, since_minutes=60, min_score=20)
    assert alert is not None
    assert [i.url[-2:] for i in alert.items] == ["ma", "fr", "nl", "ch"]  # not by score


def test_alert_note_shows_email_or_form_application() -> None:
    from internship_engine.notify.run import _note

    assert (
        _note("pfe", "MA", "eligible", "email", "rh@x.ma") == "PFE · MA · apply by email: rh@x.ma"
    )
    assert _note(None, "MA", "eligible", "form", "https://forms.gle/x") == (
        "MA · apply via form: https://forms.gle/x"
    )
    assert _note(None, "MA", "eligible", "external_url", None) == "MA"
