# Always-on internship alerts

```text
 PRIVATE repo (code + CVs + profile)          PUBLIC showcase repo (code only, fictional examples)
   CI only (its 2,000 free minutes)             CI + poll.yml on free public runners:
   scripts/export_showcase.sh  ───────────►      every 5 min fast (change-gated), every 2 h full
                                                 real CVs injected from secret CV_VARIANTS_B64
 your PC: internship-poller container
   every 5 min fast (change-gated), every 60 min full (+ Adzuna/Jooble, retries)
            \____________________ Neon Postgres ____________________/
             shared state; jobs claimed FOR UPDATE SKIP LOCKED -> each alert sent once -> Discord
```

There is no Apollo, Gmail, employer messaging, or automated application path.

## 1. Start the poller on your PC (≈10 minutes)

> **History:** until 2026-11-28 an interim poller ran inside the Claude Code
> container (`scripts/poll-loop.sh`, state + log in `offer-matching\.poll-state\`), using
> the same Neon database and Discord webhook. It survives the chat ending, but not a
> restart of that container. Before starting the dedicated container below, stop it so
> only one poller runs: in a Claude session run `kill $(cat .poll-state/poller.pid)`, or
> restart the Claude Code container.

Prerequisites: Docker Desktop running, and `offer-matching\.env` containing your Neon
`DATABASE_URL` (it already does) plus `DISCORD_WEBHOOK_URL`.

```powershell
cd C:\Users\HP\OneDrive\Desktop\mercury\workspace\offer-matching\deploy\poller
docker compose up -d --build
docker compose logs -f poller
```

What happens on first start (once, ~10–20 min because ~17,000 old jobs get scored):
1. `init-db` upgrades the Neon schema in place. It only adds columns and replaces views;
   no rows are deleted (rehearsed on the July 2026 schema).
2. `BASELINE=1 poll.sh full` ingests and ranks everything and marks it **seen without
   sending**, so your phone isn't flooded with old postings.
3. Then the loop runs: `fast` every 5 min, `full` every 30 min. Logs say
   `no change since last cycle; skipping` most of the time. That is expected.

Keep it running:
- Docker Desktop → *Settings → General → Start Docker Desktop when you sign in*.
  The container restarts on its own (`restart: unless-stopped`).
- Windows → *Power → Sleep: Never (when plugged in)*. A sleeping PC polls nothing.
- After code changes: `docker compose up -d --build`. Changes to `config/` or `cv/` apply
  on the next cycle, with no rebuild (mounted read-only).

## 2. Public showcase repo = free cloud poller

Both pollers (PC and public Actions) share Neon. Notify claims jobs with
`FOR UPDATE SKIP LOCKED`, so running both never double-sends.

**a. Create a dedicated Neon role for the public repo** (least privilege, revocable on its
own; no DDL, no DELETE). In the Neon console open your project → *SQL Editor*, database
`neondb` (or yours), and run (choose a long random password):

```sql
CREATE ROLE poller LOGIN PASSWORD 'REPLACE-with-a-long-random-password';
GRANT USAGE ON SCHEMA internship TO poller;
GRANT SELECT, INSERT, UPDATE ON ALL TABLES IN SCHEMA internship TO poller;
GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA internship TO poller;
```

The grants cover existing tables, so re-run the last two lines after any schema migration.
Create it with SQL, not the console's *Roles* page: console-created roles get
`neon_superuser`. Then take your existing connection string (*Dashboard → Connect*,
**pooled**), swap user and password for `poller`, and use the SQLAlchemy form:
`postgresql+psycopg2://poller:PASSWORD@ep-…-pooler.REGION.aws.neon.tech/neondb?sslmode=require`.
Keep the owner URL only in your PC's `.env` (the container needs it for `init-db`).

**b. Export and publish** (PowerShell, from `...\mercury\workspace`):

```powershell
# refresh the export whenever the private repo changes (run inside the Claude container
# or WSL: bash offer-matching/scripts/export_showcase.sh intern-engine-showcase)
cd intern-engine-showcase
git init -b main
git add -A
git commit -m "Internship Engine: public showcase"
# create an EMPTY public repo on github.com (no README/license), then:
git remote add origin https://github.com/brahim-chahba/intern-engine-showcase.git
git push -u origin main
```

**c. Secrets and the opt-in switch** (*public repo → Settings → Secrets and variables →
Actions*):

| Kind | Name | Value |
|---|---|---|
| Secret | `DATABASE_URL` | the `poller` URL from step a |
| Secret | `DISCORD_WEBHOOK_URL` | your private webhook |
| Secret | `CV_VARIANTS_B64` | output of `python scripts/pack_cv_variants.py` in the private repo |
| Variable | `POLL_ENABLED` | `true` (the workflow does nothing without it) |

Re-run `pack_cv_variants.py` and update the secret whenever your CVs change. Test it with
*Actions → poll → Run workflow* (tier `full`). Logs are deliberately quiet: they're public.

**d. Done (2026-11-28): cron-job.org job 8964167** (fast tier) POSTs the dispatch below at
:02, :07, … :57 UTC, and **job 8964823** (full tier: + Adzuna/Jooble) at :17 every odd hour; first firing returned 204 and the run succeeded. It authenticates with a fine-grained
token limited to `intern-engine-showcase` (verified: no access to the private repo), swapped
in on 2026-11-28 (cron API key + that token: `workspace/.secrets/corn-job_token.txt`).

**Background:** punctual triggers are required in practice. GitHub ran the 5-minute schedule only twice in 13 hours on this new repository (2026-11-28). GitHub's cron can run late. A free cron-job.org job can
`POST https://api.github.com/repos/brahim-chahba/intern-engine-showcase/dispatches` with
body `{"event_type":"poll"}`, headers `Accept: application/vnd.github+json` and
`Authorization: Bearer <fine-grained token: this repo only, Contents read+write>`, every 5 minutes.

**Neon storage.** 82 MB used of 0.5 GB (2026-11-27); 74 MB of it is last summer's Indeed
descriptions. New jobs are title-only (~1 KB), so no new project is needed. A new project
would only mean an empty database: set its URL in `.env` and the secret, then
`init-db` + `BASELINE=1 scripts/poll.sh full` (the container does this on first start
after `docker compose down -v`).

## 3. Why it's built this way

**Neon.** Neon is a good choice; keep it. The catch on the Free plan is compute: 100 CU-hours
per project per month, and the database suspends after 5 idle minutes. A query every
5 minutes would keep it awake 24/7, about 182 CU-hours a month, and you'd run out around
day 16. The poller therefore fetches the employer boards first and fingerprints the
internships they list; only if that changed does it touch Neon. Together with the 30-minute full
cycles, Neon is awake roughly a quarter of the time, about 45 CU-hours a month (estimate;
check *Neon console → Usage* after a few days). It also stops re-downloading 13 MB every
5 minutes (~3.7 GB/day). The feed's CDN only refreshes every 5 minutes (`cache-control:
max-age=300`), so polling it faster gains nothing.

**Multiple GitHub accounts.** Don't. GitHub's Terms of Service allow one free personal
account per person (plus at most one free machine account). Spreading the poll across
4–5 accounts to multiply the free minutes is the kind of use that gets every linked account
suspended, including the one that holds your projects and portfolio. The legitimate ways to
get more Actions time: public repositories (standard runners are free there), or paying.

**Kubernetes / several containers.** No benefit here. The work is one 20-second job every
5 minutes. More containers on the same PC give no extra uptime (they all stop when the PC
does), and Kubernetes adds a cluster to babysit. One container with
`restart: unless-stopped` is the right size.

## 4. If you want it running while the PC is off

| Option | Cost | 5-min? | What to know |
|---|---|---|---|
| **Old Android phone + Termux** | $0 | Yes, if charging + Wi-Fi | The most creative free always-on box. `pkg install python git postgresql` (for libpq), clone, `pip install .`, `termux-wake-lock`, then cron via `cronie` running `scripts/poll.sh`. |
| **Oracle Cloud Always Free VM** | $0 | Yes | "Reclaim" means: Oracle may **stop and delete** an Always Free VM it considers idle (95th-percentile CPU < 20% over 7 days). A poller is idle almost all the time, so it qualifies. Upgrading the account to Pay-As-You-Go exempts it from reclamation; Always Free resources stay $0, but anything beyond them is billed to your card, so create only Always Free shapes and set a budget alert. Needs a card. |
| **Google Cloud e2-micro** | $0–~$4/month | Yes | It is a **pay-as-you-go billing account with a free allowance**. You can be charged if you step outside it: a region other than us-west1/us-central1/us-east1, a disk other than 30 GB *standard*, egress over 1 GB/month, or an external IPv4 address (sources disagree on whether it's covered; plan on up to ~$4/month). Budget alerts only email you; they don't cap spending. |
| **Public "runner" repo** | $0 | ~ (GitHub cron runs late) | A separate public repo with code only (no CV/personal data; put CV text in a secret). Make it punctual by having cron-job.org call GitHub's `workflow_dispatch` API every 5 min with a fine-grained token scoped to that one repo. Scheduled workflows in public repos pause after 60 days without commits. |
| **Small VPS** (Hetzner etc.) | ~€4/month | Yes | Simplest paid option: the same `deploy/poller` compose file runs there unchanged. |

Not suitable: Cloudflare Workers free plan (10 ms CPU per run, too little for a 13 MB feed),
Vercel Hobby cron (daily), PythonAnywhere free (daily), Heroku Scheduler (10-min minimum,
paid). Google Apps Script works (90 min/day of trigger runtime on free accounts, ≈18 s
per 5-minute run) but needs a JavaScript rewrite.

## 5. Without Docker (any Linux host, cron)

```bash
python3 -m venv .venv && .venv/bin/pip install -e .
.venv/bin/internship-engine init-db
BASELINE=1 IE=.venv/bin/internship-engine scripts/poll.sh full
crontab -e   # then add:
*/5 * * * *  cd $HOME/intern-engine && IE=.venv/bin/internship-engine scripts/poll.sh fast >> poll.log 2>&1
*/30 * * * * cd $HOME/intern-engine && IE=.venv/bin/internship-engine scripts/poll.sh full >> poll.log 2>&1
```

## 6. Troubleshooting

- **DNS errors / "Cannot allocate memory" on the PC:** the Docker (WSL) VM ran out of memory
  (2026-11-28: swap 100% full) because 8 Claude Code sessions had been suspended with
  **Ctrl+Z** (state `T` in `ps`), holding ~1.3 GB. Ctrl+Z pauses a program, it does not close
  it: leave Claude Code with `/exit` or Ctrl+D. Check with `ps -eo pid,stat,cmd | grep claude`;
  a suspended session's conversation is saved, so it can be ended and resumed later.
- **Outages:** a cycle where every source fails (network down, e.g. right after the PC wakes)
  touches nothing and is retried after 60 s; a partial outage stores what arrived and the
  next full cycle runs normally.

- **No alert:** nothing new cleared score 20, or it was already delivered. Check with
  `docker compose exec poller internship-engine notify --dry-run --since-minutes 1440`.
- **Failed send:** jobs stay undelivered and are retried for 6 h (on every full cycle).
  A Discord 404 means the webhook was deleted.
- **Start over the baseline:** `docker compose down -v` (wipes the state volume), then `up -d`.
- **Alembic:** this database was bootstrapped by `init-db`. Run `alembic stamp head` once if
  you ever switch to Alembic migrations.
- **Re-alert a job:** clear its `notified_at` in Neon deliberately.
