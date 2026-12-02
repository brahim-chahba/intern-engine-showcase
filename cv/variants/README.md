# CV variants — one CV per target position

Ranking scores every job against **each** file here and keeps the best match. The winning
variant name (the file stem) is stored in `jobs.cv_variant`, shown in Discord/Telegram
alerts (`CV: ai_ml`) and in `internship-engine rank`, and used by `tailor` as its base.

| File | Used for |
|---|---|
| `<name>.md` or `<name>.txt` | Ranking (plain text embeds cleanly) |
| `<name>.tex` | `tailor --job ID` base for jobs that matched `<name>` (optional) |

A `.md` and a `.tex` with the same name are the same variant.

**Regions.** Names starting with `local_` (French CVs) are only considered for Morocco
postings (a Moroccan city or "Maroc" in the location); `worldwide_` ones only for
everything else; unprefixed names (like `ai_ml`) compete everywhere.

**Source of truth: `cvs-formations/`** (next to this repo in `mercury\workspace`):

```text
cvs-formations/
  local/       AI / Agentic / Data / Software Engineer CVs (French, Morocco) — PDF + .tex
  worldwide/   the same four for France/Europe/remote — PDF + .tex
  Tailored-v/  CVs edited by Claude (not read by ranking)
```

After adding or changing a CV there, run `python scripts/sync_cv_variants.py` (needs
`pip install -e ".[cv]"`). It writes `local_ai_engineer.md`, `worldwide_data_engineer.md`
and so on, copies the `.tex` files beside them, and the running poller uses them on its
next cycle. If this folder has no variant,
ranking falls back to `paths.cv_base` in `config/settings.yaml`.

## Rules

- **No fabrication.** Every line must be true and traceable to `config/candidate.yaml` or
  your own CV. Variants differ by *emphasis and selection*, never by invented facts.
- Make variants genuinely different (different projects first, different skills listed):
  near-identical variants score near-identically and add nothing.
- Name files after the position family, e.g. `ai_ml`, `backend_java`, `data_engineering`,
  `fullstack`. Keep names short: they appear in every alert.
- This folder is committed (the repository is private). Remove it before publishing any
  public showcase repository.

## Current variants

Synced 2026-11-28 from `cvs-formations` (contact lines removed; the PDFs stay the source).

| Variant | Source PDF | Used for |
|---|---|---|
| `local_ai_engineer` | `local/PFE-brahimchahba-cv-aieng.pdf` | Morocco postings (French) |
| `local_agentic_engineer` | `local/PFE-brahimchahba-Agentic.pdf` | Morocco postings (French) |
| `local_data_engineer` | `local/brahimchahba-PFE-cv-dataeng.pdf` | Morocco postings (French) |
| `local_software_engineer` | `local/brahimchahba-PFE-cv-SWE.pdf` | Morocco postings (French) |
| `worldwide_ai_engineer` | `world-wide/brahimchahba-AIeng-cv.pdf` | France / Europe / remote (English) |
| `worldwide_agentic_engineer` | `world-wide/brahimchahba-agentic-cv.pdf` | France / Europe / remote (English) |
| `worldwide_data_engineer` | `world-wide/brahimchahba-dataeng-cv.pdf` | France / Europe / remote (English) |
| `worldwide_software_engineer` | `world-wide/brahimchahba-SWE-cv.pdf` | France / Europe / remote (English) |

LaTeX sources: drop `.tex` files next to the PDFs and re-run the sync; they are copied here
as `<variant>.tex` for `tailor`.
