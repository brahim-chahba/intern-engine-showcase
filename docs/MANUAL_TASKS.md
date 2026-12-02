# Manual tasks (updated 2026-11-30; PC poller rebuilt and running)

What the engine cannot do for you: actions that need your login, your identity, or a
portal's permission, and portals whose terms or robots.txt forbid automated access.

## One-time actions

| # | Task | Why | How | Unblocks |
|---|---|---|---|---|
| 1 | **Register France Travail API** | Needs an account in your name | francetravail.io → *Mes applications* → API "Offres d'emploi v2"; save client ID + secret in `workspace\.secrets\francetravail.txt` | France Travail offers |
| 2 | **Register Careerjet v4** | Partner account required | careerjet.com/partners/api; save the key in `workspace\.secrets\careerjet.txt` | Optioncarrière (FR) |
| 3 | **Request a Jooble Netherlands key** | Jooble keys are per country site | nl.jooble.org/api/about; save in `workspace\.secrets\jooble_token.txt` as `nl.jooble:` + key | More Dutch internships |
| 4 | **Rotate the broad GitHub token** | It sat in cron-job.org for ~1 h before the narrow one replaced it | GitHub → Settings → Developer settings → regenerate; update `workspace\.secrets\github_token.txt` | Hygiene |

## Portals that stay manual (blocked or unreachable — set up their email alerts once)

| Country | Portal | Pri. | Why not automated | Suggested alert |
|---|---|---|---|---|
| MA | Emploi.ma | P1 | blocks automated clients (403) | Stage · Informatique |
| MA | ANAPEC | P1 | unreachable from automated clients | — |
| MA | PFE Daba, Jobo.ma | P2 | terms forbid scraping / automated use | PFE · IT |
| MA | MarocAnnonces | P2 | robots.txt disallows listings | — |
| MA | Emploi-public.ma | P3 | robots allows, but no feed or API; public-sector competitions (low internship relevance) | check occasionally |
| FR | APEC — Stages | P0 | blocks automated clients (403) | Stage · Bac+5 · informatique |
| FR | Welcome to the Jungle | P0 | no public job feed | Stage · Data / IA / Software |
| FR | JobTeaser | P0 | behind your school login | via ENSAH career center |
| FR | 1jeune1solution | P1 | no public stage API | Stage · informatique |
| NL | Magnet.me, Stageplaza | P0 | no public feed / API | Internship · AI / software |
| NL | Integrand, Werk.nl, IamExpat, The Hub | P1 | no public job feed / API (Integrand's feed is its blog) | Internship · IT / data |
| NL | Stagemarkt, Nationale Vacaturebank, YoungCapital | P2 | no public feed; Stagemarkt is vocational | — |

## Already automated (no action needed)

Scraped from the PC poller since 2026-11-29 (user decision): Stagiaires.ma, Stage.ma
(every 5 min), ReKrute, HelloWork, LinkedIn, Indeed (hourly).

Morocco: Dreamjob.ma (RSS, PC poller only), Jobsquare.ma (RSS), Jooble MA.
France: Stage.fr (RSS), Adzuna FR, Jooble FR. Netherlands: Adzuna NL with Dutch terms
(stage, afstudeerstage, meewerkstage, HBO/WO stage, graduation/thesis internship).
Everywhere: 24 employer ATS boards. Alerts go to Discord once, Morocco > France > Netherlands.
