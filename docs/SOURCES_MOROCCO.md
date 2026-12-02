# Moroccan sources (reviewed 2026-11-28)

Morocco is priority #1. Many PFE offers appear as *stage de fin d'études*, *pré-embauche*,
*Bac+5* or one-off employer campaigns, often answered by **email** or a **form**, so jobs
carry `application_method` (`external_url` / `email` / `form`) and `apply_to`.

| Portal | Pri. | Status | How | Evidence |
|---|---|---|---|---|
| Dreamjob.ma | P0 | **automated** | RSS `dreamjob.ma/stage/feed/` (stage/PFE campaigns); pages block bots, so link-out only | feed published by the site |
| Jobsquare.ma | P2 | **automated** | RSS `jobsquare.ma/rss/` advertised in the page head | `<link rel=alternate>` |
| Jooble (MA) | — | **automated** | official API, `JOOBLE_API_KEY_MA`; its offers come from joinrs, Workday, SmartRecruiters, moncallcenter.ma… — **not** ReKrute / Emploi.ma (checked 2026-11-28) | API key |
| ReKrute | P0 | manual | robots.txt allow-lists named crawlers only, disallows `/offres.html`; 403 to clients | robots.txt |
| Stage.ma | P0 | manual | CGU §6: "Toute extraction automatisée du site (robots, copie en masse) est interdite." | stage.ma/cgu-cgv |
| Stagiaires.ma | P0 | **ask** | robots allows, but no feed/API/terms found: request a feed or permission (below) | — |
| Emploi.ma | P1 | manual | 403 to automated clients (anti-bot, not to be bypassed); use its email alerts | — |
| ANAPEC | P1 | manual | unreachable from automated clients | — |
| PFE Daba | P2 | manual | Conditions §4: "Scraping — Extraction automatique de données" prohibited | pfedaba.ma/conditions |
| Jobo.ma | P2 | manual | Conditions §6: automated use prohibited | jobo.ma/conditions |
| MarocAnnonces | P2 | manual | robots.txt disallows listing pages | robots.txt |
| Emploi-public.ma | P3 | not integrated | no feed; public competitions, low internship relevance | — |

Status lives in `config/source_catalog.json` (`access_method`, `notes`, `reviewed_on`); the
registry only runs `official_api` / `public_ats` / `rss` sources.

## Manual routine (5 minutes a day)

ReKrute and Emploi.ma are not covered by any automated source, so their alerts matter most.
Saved searches with email alerts where offered: ReKrute (Stage PFE · Informatique), Stage.ma,
Emploi.ma, PFE Daba, Jobo.ma, Stagiaires.ma (until a feed exists).

## Permission request (Stagiaires.ma, or any portal above)

> Objet : Flux RSS / accès automatisé à vos offres de stage — usage personnel
>
> Bonjour,
>
> Je suis élève ingénieur en dernière année (ENSAH) et je recherche un stage PFE en IA /
> data / logiciel. J'utilise un petit outil personnel qui m'envoie une notification quand
> une offre pertinente est publiée (aucune republication, aucun contact des recruteurs,
> lien direct vers votre page pour postuler).
>
> Proposez-vous un flux RSS ou une API pour vos offres de stage ? À défaut, m'autorisez-vous
> à consulter automatiquement la page des offres une fois toutes les 30 minutes au maximum ?
>
> Merci d'avance,
> Brahim Chahba
