"""Parse the base CV into a clean text profile for embedding.

Phase 1 supports LaTeX (``.tex``, the configured base format) and plain text
(``.txt``/``.md``). For ``.tex`` we extract the document body and strip commands so
the embedding sees the candidate's real words (stack, projects, metrics) rather than
preamble noise. PDF/DOCX parsing can be added later behind the same function.
"""

from __future__ import annotations

import re
from pathlib import Path

_DOCUMENT_RE = re.compile(r"\\begin\{document\}(.*)\\end\{document\}", re.DOTALL)
_COMMENT_RE = re.compile(r"(?<!\\)%.*")
_ENV_RE = re.compile(r"\\(?:begin|end)\{[^}]*\}")
_COMMAND_RE = re.compile(r"\\[a-zA-Z@]+\*?(?:\[[^\]]*\])?")
_BRACES_RE = re.compile(r"[{}]")
_WS_RE = re.compile(r"\s+")

SUPPORTED_SUFFIXES = (".tex", ".txt", ".md")


def parse_cv(path: Path) -> str:
    """Return clean profile text from the CV at ``path``.

    Raises ``FileNotFoundError`` if missing and ``ValueError`` for unsupported formats.
    """
    if not path.exists():
        raise FileNotFoundError(f"CV not found: {path}")

    suffix = path.suffix.lower()
    if suffix not in SUPPORTED_SUFFIXES:
        raise ValueError(
            f"Unsupported CV format {suffix!r}; supported: {', '.join(SUPPORTED_SUFFIXES)}"
        )

    text = path.read_text(encoding="utf-8")
    if suffix == ".tex":
        text = _strip_latex(text)
    return _normalize_whitespace(text)


def _strip_latex(text: str) -> str:
    match = _DOCUMENT_RE.search(text)
    body = match.group(1) if match else text
    body = _COMMENT_RE.sub("", body)
    body = _ENV_RE.sub(" ", body)
    body = _COMMAND_RE.sub(" ", body)
    body = _BRACES_RE.sub(" ", body)
    body = body.replace("$", " ").replace("&", " ").replace("~", " ")
    return body


def _normalize_whitespace(text: str) -> str:
    return _WS_RE.sub(" ", text).strip()
