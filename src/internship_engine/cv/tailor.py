"""Per-role CV tailoring — a THIN wrapper around the offermaxing skill (CLAUDE.md §9).

This module does NOT reimplement offermaxing's rewrite logic. It owns the deterministic
plumbing the skill leans on:
  * locate ``pdflatex`` (PATH / $PDFLATEX / known MiKTeX locations),
  * **compile the LaTeX and read the real page count** + overfull boxes,
  * enforce the one-page rule by compiling, never by eyeballing (offermaxing §5),
  * write a per-role file ``CV_Brahim_<Company>.tex`` (company in the filename only,
    never in the CV body).

The creative rewrite is delegated to a ``tailor_fn`` (the offermaxing skill / an LLM
backend). Injecting it keeps this layer testable and honest — facts come from the CV
and ``config/candidate.yaml``, never invented here.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from sqlalchemy.orm import Session, sessionmaker

from internship_engine.config import REPO_ROOT, get_config
from internship_engine.log import get_logger
from internship_engine.warehouse.db import get_session_factory, session_scope
from internship_engine.warehouse.models import Job

log = get_logger(__name__)

_PAGES_RE = re.compile(r"Output written on .*?\((\d+) pages?")
_OVERFULL_RE = re.compile(r"Overfull \\hbox")

_MIKTEX_CANDIDATES: tuple[Path, ...] = (
    Path.home() / "AppData/Local/Programs/MiKTeX/miktex/bin/x64/pdflatex.exe",
    Path("C:/Program Files/MiKTeX/miktex/bin/x64/pdflatex.exe"),
)


class TailorError(RuntimeError):
    """CV tailoring failed (missing toolchain, compile error, or page-count violation)."""


def find_pdflatex(explicit: str | None = None) -> Path:
    """Locate ``pdflatex`` via explicit arg, ``$PDFLATEX``, PATH, then MiKTeX defaults."""
    for candidate in (explicit, os.environ.get("PDFLATEX")):
        if candidate and Path(candidate).exists():
            return Path(candidate)
    on_path = shutil.which("pdflatex")
    if on_path:
        return Path(on_path)
    for candidate_path in _MIKTEX_CANDIDATES:
        if candidate_path.exists():
            return candidate_path
    raise TailorError("pdflatex not found. Install MiKTeX/TeX Live or set $PDFLATEX.")


@dataclass(frozen=True)
class CompileResult:
    tex_path: Path
    pdf_path: Path | None
    pages: int | None
    overfull_boxes: int
    returncode: int

    @property
    def ok(self) -> bool:
        # A partial PDF can survive a halted compile, so require a clean exit too.
        return self.returncode == 0 and self.pdf_path is not None

    @property
    def is_clean_one_pager(self) -> bool:
        return self.ok and self.pages == 1 and self.overfull_boxes == 0


def compile_tex(
    tex_path: Path, *, out_dir: Path | None = None, pdflatex: str | None = None, runs: int = 1
) -> CompileResult:
    """Compile ``tex_path`` and report the real page count + overfull-box count."""
    exe = find_pdflatex(pdflatex)
    out = out_dir or tex_path.parent
    out.mkdir(parents=True, exist_ok=True)
    log_text = ""
    returncode = 0
    for _ in range(max(1, runs)):
        proc = subprocess.run(
            [
                str(exe),
                "-interaction=nonstopmode",
                "-halt-on-error",
                f"-output-directory={out}",
                str(tex_path),
            ],
            capture_output=True,
            text=True,
            cwd=str(tex_path.parent),
        )
        log_text = (proc.stdout or "") + "\n" + (proc.stderr or "")
        returncode = proc.returncode
    # pdflatex wraps log lines at ~79 chars, which can split "Output written ... (N
    # pages)" across a newline; flatten whitespace before reading the page count.
    flat = re.sub(r"\s+", " ", log_text)
    pages_match = _PAGES_RE.search(flat)
    pages = int(pages_match.group(1)) if pages_match else None
    overfull = len(_OVERFULL_RE.findall(log_text))
    pdf = out / (tex_path.stem + ".pdf")
    return CompileResult(
        tex_path=tex_path,
        pdf_path=pdf if pdf.exists() else None,
        pages=pages,
        overfull_boxes=overfull,
        returncode=returncode,
    )


def assert_one_page(result: CompileResult) -> None:
    """Raise unless the CV compiled to exactly one page (offermaxing §5)."""
    if not result.ok:
        raise TailorError(f"CV failed to compile: {result.tex_path}")
    if result.pages != 1:
        raise TailorError(f"CV is {result.pages} page(s); must be exactly 1: {result.tex_path}")


def tailored_cv_filename(company: str) -> str:
    """``CV_Brahim_<Company>.tex`` — company appears in the filename, never the body."""
    slug = re.sub(r"[^A-Za-z0-9]+", "_", company).strip("_") or "Role"
    return f"CV_Brahim_{slug}.tex"


@dataclass(frozen=True)
class TailorRequest:
    company: str
    role_title: str
    job_description: str
    base_cv_path: Path


@dataclass(frozen=True)
class TailorResult:
    cv_tex_path: Path
    compile: CompileResult


#: The offermaxing rewrite step: base CV + role -> tailored .tex source (no invention).
TailorFn = Callable[[TailorRequest], str]


def _base_cv(cv_variant: str | None) -> Path:
    """The LaTeX variant ranking picked for the job if one exists, else ``paths.cv_base``."""
    paths = get_config().app.paths
    if cv_variant:
        variant_tex = REPO_ROOT / paths.cv_variants_dir / f"{cv_variant}.tex"
        if variant_tex.exists():
            return variant_tex
    return REPO_ROOT / paths.cv_base


def run_tailor(
    job_id: int,
    *,
    tailor_fn: TailorFn | None = None,
    session_factory: sessionmaker[Session] | None = None,
    base_cv_path: Path | None = None,
    out_dir: Path | None = None,
) -> TailorResult:
    """Tailor the base CV for a job, compile it, and verify it is one page.

    The rewrite is delegated to ``tailor_fn`` (the offermaxing skill / LLM backend); if
    none is given we refuse rather than fabricate a tailored CV.
    """
    factory = session_factory or get_session_factory()

    with session_scope(factory) as session:
        job = session.get(Job, job_id)
        if job is None:
            raise TailorError(f"Job {job_id} not found.")
        base = base_cv_path or _base_cv(job.cv_variant)
        request = TailorRequest(
            company=job.company or "Role",
            role_title=job.title,
            job_description=job.description or "",
            base_cv_path=base,
        )

    if tailor_fn is None:
        raise TailorError(
            "No tailor_fn provided. The per-role rewrite uses the offermaxing skill; "
            "run offermaxing (or inject a tailor_fn) to produce the tailored .tex."
        )

    tex_source = tailor_fn(request)
    destination = out_dir or (REPO_ROOT / "data" / "cv")
    destination.mkdir(parents=True, exist_ok=True)
    cv_path = destination / tailored_cv_filename(request.company)
    cv_path.write_text(tex_source, encoding="utf-8")

    result = compile_tex(cv_path, out_dir=destination, runs=2)
    assert_one_page(result)
    log.info("cv_tailored", job_id=job_id, company=request.company, pages=result.pages)
    return TailorResult(cv_tex_path=cv_path, compile=result)
