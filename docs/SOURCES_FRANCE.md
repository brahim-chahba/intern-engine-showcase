# French sources (reviewed 2026-11-28)

| Portal | Pri. | Status | How / why | Evidence |
|---|---|---|---|---|
| Stage.fr | P0 | **automated** | published RSS `stage.fr/feeds/rss.xml` (employer = `dc:creator`, city = start of description) | feed |
| Adzuna (FR) | — | **automated** | official API (keys in `.env`) | API |
| Jooble (FR) | — | **automated** | official API, `JOOBLE_API_KEY_FR` | API |
| Employer ATS boards | — | **automated** | 24 boards (Sopra Steria, Datadog, Doctolib, Theodo…) | `config/employers.yaml` |
| France Travail | P1 | **needs your registration** | official API *Offres d'emploi v2* (OAuth client credentials) | francetravail.io |
| Optioncarrière (Careerjet) | P2 | **needs your registration** | legacy API closed; v4 partner API needs a partner account | careerjet.com/partners/api |
| HelloWork — Data & IA | P0 | manual | CGU art. 1: automated systems are "utilisateurs non légitimes" | hellowork.com/fr-fr/cgu.html |
| APEC — Stages | P0 | manual | 403 to automated clients (not to be bypassed) | — |
| Welcome to the Jungle | P0 | manual | no public job feed; the Algolia key now 403; API is employer-side | — |
| JobTeaser | P0 | manual | offers behind a student (school) login | — |
| 1jeune1solution | P1 | manual (+ dedupe) | no documented public stage API; re-lists HelloWork / JobTeaser / Stage.fr / France Travail | — |
| La Bonne Alternance | P2 | not integrated | alternance only: not open to a non-EU student | API docs |
| Meteojob | P2 | manual | its RSS is the blog, not offers | rss.xml |
| Indeed, LinkedIn Jobs | P1 | manual / alerts | terms forbid automated access (CLAUDE.md rule 3) | — |

**Deduplication.** The same role often arrives from several places (employer ATS, Adzuna,
Jooble, Stage.fr, and 1jeune1solution which re-lists HelloWork / JobTeaser / Stage.fr).
Alerts and the `openings` report keep one row per *company + title* (best-scored copy),
and every copy is marked delivered.

## Registrations that need you (free)

1. **France Travail** — https://francetravail.io → create an account → *Mes applications* →
   new application → subscribe to the API **"Offres d'emploi v2"**. Save the **client ID** and
   **client secret** in `workspace\.secrets\francetravail.txt` (two lines).
2. **Careerjet (Optioncarrière)** — https://www.careerjet.com/partners/api → partner sign-up →
   API key (v4). Save it in `workspace\.secrets\careerjet.txt`.

Tell Claude when they are saved: the adapters are added and validated live against them.

## Manual routine

Alerts on HelloWork (Data & IA, stage), APEC (stage, Bac+5), WTTJ (stage, data/IA),
JobTeaser (via school), 1jeune1solution (stage, informatique).
