"""CLI wiring: commands reach their layer entrypoint; rank renders its result."""

from __future__ import annotations

from pathlib import Path

import pytest
from typer.testing import CliRunner

from internship_engine.cli import app
from internship_engine.matching.embedder import HashingEmbedder
from internship_engine.matching.rank import RankedJob

runner = CliRunner()


def test_help_lists_every_command() -> None:
    result = runner.invoke(app, ["--help"])
    assert result.exit_code == 0
    for name in ("scrape", "rank", "notify", "tailor", "digest", "load-connections"):
        assert name in result.output
    assert "outreach" not in result.output


def test_load_connections_reports_count(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("internship_engine.cli.load_connections", lambda csv: 42)
    result = runner.invoke(app, ["load-connections", "--csv", "Connections.csv"])
    assert result.exit_code == 0
    assert "Loaded 42 connections" in result.output


def test_tailor_requires_job_id() -> None:
    result = runner.invoke(app, ["tailor"])  # missing required --job
    assert result.exit_code != 0
    assert not isinstance(result.exception, NotImplementedError)


def test_tailor_invokes_run_tailor(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: dict[str, int] = {}
    monkeypatch.setattr(
        "internship_engine.cli.run_tailor", lambda job: seen.__setitem__("job", job)
    )
    result = runner.invoke(app, ["tailor", "--job", "7"])
    assert result.exit_code == 0
    assert seen == {"job": 7}


def test_rank_renders_shortlist(monkeypatch: pytest.MonkeyPatch) -> None:
    shortlist = [
        RankedJob(
            job_id=1,
            title="Backend Intern",
            company="Freterium",
            city=None,
            is_remote=True,
            score=87.5,
        ),
        RankedJob(
            job_id=2,
            title="ML Intern",
            company="Agenz",
            city="Casablanca",
            is_remote=False,
            score=72.0,
        ),
    ]
    monkeypatch.setattr("internship_engine.cli.run_rank", lambda size, **kwargs: shortlist)
    result = runner.invoke(app, ["rank"])
    assert result.exit_code == 0
    assert "Backend Intern" in result.output
    assert "87.5" in result.output
    assert "remote" in result.output
    assert "Casablanca" in result.output


def test_rank_empty_shortlist(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("internship_engine.cli.run_rank", lambda size, **kwargs: [])
    result = runner.invoke(app, ["rank"])
    assert result.exit_code == 0
    assert "No jobs" in result.output


def test_rank_fast_uses_hashing_embedder(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: dict[str, object] = {}

    def fake_rank(size: int | None, **kwargs: object) -> list[RankedJob]:
        seen.update(kwargs)
        return []

    monkeypatch.setattr("internship_engine.cli.run_rank", fake_rank)
    result = runner.invoke(app, ["rank", "--fast", "--only-unscored", "--min-score", "20"])
    assert result.exit_code == 0
    embedder = seen["embedder"]
    assert isinstance(embedder, HashingEmbedder)
    assert embedder.name == "hashing-fast"
    assert seen["min_score"] == 20.0
    assert seen["only_unscored"] is True


def test_scrape_renders_summary(monkeypatch: pytest.MonkeyPatch) -> None:
    from internship_engine.discovery.ingest import IngestSummary

    summary = IngestSummary(
        sources_run=2, sources_failed=1, jobs_seen=5, jobs_new=3, errors=["wttj: down"]
    )
    monkeypatch.setattr("internship_engine.cli.run_ingest", lambda source, gate_file: summary)
    result = runner.invoke(app, ["scrape"])
    assert result.exit_code == 0
    assert "jobs seen: 5" in result.output
    assert "wttj: down" in result.output


def test_digest_writes_file(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr("internship_engine.cli.build_digest", lambda target: "# digest")
    out = tmp_path / "d.md"
    result = runner.invoke(app, ["digest", "--output", str(out)])
    assert result.exit_code == 0
    assert "Digest written to" in result.output


def test_help_text_is_windows_console_safe() -> None:
    """Authored help must encode on a legacy Windows console (cp1252).

    CliRunner captures to a UTF-8 buffer, so it would happily pass a ``->`` written
    as ``→``; on a real cp1252 console Rich's writer raises. Guard the strings.
    """
    texts: list[str] = [app.info.help or ""]
    for command in app.registered_commands:
        if command.help:
            texts.append(command.help)
        elif command.callback is not None and command.callback.__doc__:
            texts.append(command.callback.__doc__)
    for text in texts:
        text.encode("cp1252")  # raises UnicodeEncodeError on non-cp1252 glyphs


@pytest.mark.parametrize(
    ("flags", "expected"),
    [
        ([], "Alert sent: 1 new high-fit role(s)."),
        (["--dry-run"], "[dry run] would alert on 1 role(s):"),
        (["--baseline"], "Baseline: marked 1 existing role(s) as notified (none sent)."),
    ],
)
def test_notify_renders_each_mode(
    monkeypatch: pytest.MonkeyPatch, flags: list[str], expected: str
) -> None:
    from internship_engine.notify.base import AlertItem, FreshAlert

    seen: dict[str, object] = {}
    alert = FreshAlert(360, [AlertItem(70.0, "ML Intern", "Acme", "remote", "https://x")])

    def fake_run_notify(**kwargs: object) -> FreshAlert:
        seen.update(kwargs)
        return alert

    monkeypatch.setattr("internship_engine.cli.run_notify", fake_run_notify)
    result = runner.invoke(app, ["notify", *flags])
    assert result.exit_code == 0, result.output
    assert expected in result.output
    assert seen["since_minutes"] == 360  # default retry window
    assert seen["limit"] == 10
    assert seen["baseline"] is ("--baseline" in flags)


def test_notify_reports_nothing_fresh(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("internship_engine.cli.run_notify", lambda **_: None)
    result = runner.invoke(app, ["notify"])
    assert result.exit_code == 0
    assert "nothing to send" in result.output


def test_scrape_gate_exits_3_when_unchanged(monkeypatch: pytest.MonkeyPatch) -> None:
    from internship_engine.discovery.ingest import IngestSummary

    seen: dict[str, object] = {}

    def fake(source: object, gate_file: object) -> IngestSummary:
        seen["gate"] = gate_file
        return IngestSummary(unchanged=True, jobs_seen=7)

    monkeypatch.setattr("internship_engine.cli.run_ingest", fake)
    result = runner.invoke(app, ["scrape", "--gate", "state/fp"])
    assert result.exit_code == 3
    assert "database untouched" in result.output and str(seen["gate"]).endswith("fp")


def test_sources_lists_registry() -> None:
    result = runner.invoke(app, ["sources", "--country", "MA"])
    assert result.exit_code == 0
    assert "rekrute-stage-pfe" in result.output and "manual" in result.output
    auto = runner.invoke(app, ["sources", "--automatable"])
    assert "[adapter: greenhouse]" in auto.output and "rekrute-stage-pfe" not in auto.output


def test_scrape_exits_4_when_every_source_failed(monkeypatch: pytest.MonkeyPatch) -> None:
    from internship_engine.discovery.ingest import IngestSummary

    monkeypatch.setattr(
        "internship_engine.cli.run_ingest",
        lambda source, gate_file: IngestSummary(sources_run=6, sources_failed=6),
    )
    assert runner.invoke(app, ["scrape"]).exit_code == 4
