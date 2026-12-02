"""CV tailoring wrapper: pdflatex discovery, compile-to-verify page count, naming."""

from __future__ import annotations

from pathlib import Path

import pytest

from internship_engine.cv.tailor import (
    TailorError,
    assert_one_page,
    compile_tex,
    find_pdflatex,
    run_tailor,
    tailored_cv_filename,
)
from internship_engine.warehouse.db import make_session_factory, session_scope
from internship_engine.warehouse.models import Job

ONE_PAGE = "\n".join(
    [r"\documentclass{article}", r"\begin{document}", "One page only.", r"\end{document}"]
)
TWO_PAGE = "\n".join(
    [
        r"\documentclass{article}",
        r"\begin{document}",
        "Page one.",
        r"\newpage",
        "Page two.",
        r"\end{document}",
    ]
)


@pytest.fixture
def pdflatex() -> str:
    try:
        return str(find_pdflatex())
    except TailorError:
        pytest.skip("pdflatex not available on this machine")


def test_filename_sanitization() -> None:
    assert tailored_cv_filename("Freterium") == "CV_Brahim_Freterium.tex"
    assert tailored_cv_filename("FGM Technologies!") == "CV_Brahim_FGM_Technologies.tex"
    assert tailored_cv_filename("") == "CV_Brahim_Role.tex"


def test_find_pdflatex_explicit(tmp_path: Path) -> None:
    fake = tmp_path / "pdflatex.exe"
    fake.write_text("stub", encoding="utf-8")
    assert find_pdflatex(str(fake)) == fake


def test_find_pdflatex_not_found(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("PDFLATEX", raising=False)
    monkeypatch.setattr("internship_engine.cv.tailor.shutil.which", lambda _name: None)
    monkeypatch.setattr("internship_engine.cv.tailor._MIKTEX_CANDIDATES", ())
    with pytest.raises(TailorError, match="pdflatex not found"):
        find_pdflatex()


def test_compile_one_page(tmp_path: Path, pdflatex: str) -> None:
    tex = tmp_path / "cv.tex"
    tex.write_text(ONE_PAGE, encoding="utf-8")
    result = compile_tex(tex, pdflatex=pdflatex)
    assert result.ok
    assert result.pages == 1
    assert_one_page(result)  # must not raise


def test_compile_two_pages_fails_one_page_check(tmp_path: Path, pdflatex: str) -> None:
    tex = tmp_path / "cv.tex"
    tex.write_text(TWO_PAGE, encoding="utf-8")
    result = compile_tex(tex, pdflatex=pdflatex)
    assert result.pages == 2
    with pytest.raises(TailorError, match="must be exactly 1"):
        assert_one_page(result)


def _seed_job(engine: object) -> int:
    factory = make_session_factory(engine)  # type: ignore[arg-type]
    with session_scope(factory) as session:
        job = Job(
            source="indeed", job_url="https://x/cvjob", title="Backend Intern", company="Freterium"
        )
        session.add(job)
        session.flush()
        return job.id


def test_run_tailor_requires_tailor_fn(pg_engine: object, init_sql: str) -> None:
    with pg_engine.begin() as conn:  # type: ignore[attr-defined]
        conn.exec_driver_sql(init_sql)
    job_id = _seed_job(pg_engine)
    factory = make_session_factory(pg_engine)  # type: ignore[arg-type]
    with pytest.raises(TailorError, match="No tailor_fn"):
        run_tailor(job_id, tailor_fn=None, session_factory=factory)


def test_run_tailor_end_to_end(
    pg_engine: object, init_sql: str, tmp_path: Path, pdflatex: str
) -> None:
    with pg_engine.begin() as conn:  # type: ignore[attr-defined]
        conn.exec_driver_sql(init_sql)
    job_id = _seed_job(pg_engine)
    factory = make_session_factory(pg_engine)  # type: ignore[arg-type]

    result = run_tailor(
        job_id,
        tailor_fn=lambda _req: ONE_PAGE,
        session_factory=factory,
        base_cv_path=tmp_path / "base.tex",
        out_dir=tmp_path,
    )
    assert result.cv_tex_path.name == "CV_Brahim_Freterium.tex"
    assert result.compile.pages == 1


def test_base_cv_prefers_matching_tex_variant(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from internship_engine.config import get_config
    from internship_engine.cv import tailor

    variants = tmp_path / "cv" / "variants"
    variants.mkdir(parents=True)
    (variants / "ai_ml.tex").write_text("x", encoding="utf-8")
    monkeypatch.setattr(tailor, "REPO_ROOT", tmp_path)

    assert tailor._base_cv("ai_ml") == variants / "ai_ml.tex"
    base = tmp_path / get_config().app.paths.cv_base
    assert tailor._base_cv("backend") == base  # no .tex for that variant
    assert tailor._base_cv(None) == base
