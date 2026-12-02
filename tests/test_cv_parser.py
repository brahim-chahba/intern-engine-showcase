"""CV parsing: LaTeX body extraction, format guards."""

from __future__ import annotations

from pathlib import Path

import pytest

from internship_engine.config import REPO_ROOT
from internship_engine.matching.cv_parser import parse_cv

SYNTHETIC_TEX = r"""
\documentclass{article}
\usepackage{geometry}
% a comment with secret_preamble_word
\begin{document}
\section*{Skills}
\textbf{Python} and \textbf{Spring Boot} for backend; RAG with LangChain.
\end{document}
"""


def test_tex_extracts_body_drops_preamble(tmp_path: Path) -> None:
    cv = tmp_path / "cv.tex"
    cv.write_text(SYNTHETIC_TEX, encoding="utf-8")
    text = parse_cv(cv)

    assert "Python" in text
    assert "Spring Boot" in text
    assert "LangChain" in text
    # preamble + commands + comments are gone
    assert "documentclass" not in text
    assert "geometry" not in text
    assert "secret_preamble_word" not in text
    assert "textbf" not in text


def test_parses_sample_latex_cv() -> None:
    text = parse_cv(REPO_ROOT / "tests" / "fixtures" / "sample_cv.tex")
    for token in ("Spring Boot", "Python", "RAG", "Java", "LangChain"):
        assert token in text, f"expected {token!r} in parsed CV"
    assert "inline comment" not in text and "itemize" not in text


def test_plain_text_passthrough(tmp_path: Path) -> None:
    cv = tmp_path / "cv.txt"
    cv.write_text("Python   Java\n\nSpring Boot", encoding="utf-8")
    assert parse_cv(cv) == "Python Java Spring Boot"


def test_unsupported_format_raises(tmp_path: Path) -> None:
    cv = tmp_path / "cv.pdf"
    cv.write_bytes(b"%PDF-1.7")
    with pytest.raises(ValueError, match="Unsupported CV format"):
        parse_cv(cv)


def test_missing_file_raises(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        parse_cv(tmp_path / "nope.tex")
