"""Pack cv/variants/*.md|*.txt into one base64 string for the CV_VARIANTS_B64 secret.

    python scripts/pack_cv_variants.py > cv_variants.b64     # then paste into the secret

The public showcase repository never contains real CVs; its poll workflow unpacks this
secret into cv/variants at run time. GitHub secrets are limited to 48 KB.
"""

from __future__ import annotations

import base64
import io
import sys
import tarfile
from pathlib import Path

VARIANTS = Path(__file__).resolve().parents[1] / "cv" / "variants"
LIMIT = 48 * 1024


def pack(folder: Path = VARIANTS) -> str:
    files = sorted(
        p for p in folder.iterdir() if p.suffix in (".md", ".txt") and p.stem.upper() != "README"
    )
    if not files:
        raise SystemExit(f"No CV variants (*.md, *.txt) in {folder}")
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w:gz") as tar:
        for path in files:
            tar.add(path, arcname=path.name)
    encoded = base64.b64encode(buffer.getvalue()).decode("ascii")
    if len(encoded) > LIMIT:
        raise SystemExit(f"Packed size {len(encoded)} B exceeds the 48 KB secret limit")
    names = ", ".join(p.name for p in files)
    print(f"Packed {len(files)} variant(s) ({names}); {len(encoded)} B", file=sys.stderr)
    return encoded


if __name__ == "__main__":
    print(pack())
