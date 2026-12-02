#!/usr/bin/env bash
# One alert cycle: discover -> rank only new jobs -> notify once. Host-agnostic: run it
# from cron/systemd on a VM, a Raspberry Pi, the Docker poller, or a GitHub Actions runner.
#
#   scripts/poll.sh fast     # employer ATS boards (config/employers.yaml) — every 5 minutes
#   scripts/poll.sh full     # + aggregator APIs (Adzuna, Jooble; need keys) — every 30-120 min
#   BASELINE=1 scripts/poll.sh full   # first run on a new database: mark backlog, send nothing
#
# Env: DATABASE_URL and DISCORD_WEBHOOK_URL (or TELEGRAM_*), read from the environment or
# the repo's .env. Optional: MIN_SCORE (default 20), SINCE_MINUTES (default 360 — also how
# long a failed delivery keeps retrying), IE (CLI path, default internship-engine),
# STATE_DIR (default .poll-state), FORCE=1 (skip the unchanged check), QUIET=1 (drop
# command output such as shortlists; warnings/errors still show — for public CI logs).
#
# The fast tier fetches every board first and fingerprints the internships it found
# (`scrape --gate`). If nothing changed since the last successful cycle, it stops without
# touching the database, so Neon's free compute can scale to zero between real changes.
# Delivery retries happen on every cycle that does reach the database, and on every full run.
set -uo pipefail

ats=(--source greenhouse --source lever --source ashby --source smartrecruiters
     --source recruitee --source personio --source dreamjob --source jobsquare
     --source stagefr)  # + MA / FR feeds
# POLL_SCRAPERS=1 (PC poller): also the portal scrapers. Small Moroccan listing pages
# (one request each) every cycle; search-based boards hourly. Cloud runners leave it unset.
fast_scrapers=() full_scrapers=()
if [ "${POLL_SCRAPERS:-0}" = "1" ]; then
  fast_scrapers=(--source stagiairesma --source stagema)
  full_scrapers=(--source rekrute --source hellowork --source linkedin --source indeed)
fi
tier="${1:-fast}"
case "$tier" in
  fast) sources=("${ats[@]}" "${fast_scrapers[@]}") ;;
  full) sources=("${ats[@]}" "${fast_scrapers[@]}" --source adzuna --source jooble "${full_scrapers[@]}") ;;
  *) echo "usage: $0 fast|full" >&2; exit 2 ;;
esac

cd "$(dirname "$0")/.."
IE="${IE:-internship-engine}"
MIN_SCORE="${MIN_SCORE:-20}"
SINCE_MINUTES="${SINCE_MINUTES:-360}"
STATE_DIR="${STATE_DIR:-.poll-state}"
mkdir -p "$STATE_DIR"

# One cycle at a time: a slow full run must not overlap the next fast run.
exec 9>"${TMPDIR:-/tmp}/internship-engine-poll.lock"
flock -n 9 || { echo "previous poll still running; skipping"; exit 0; }

ie() { if [ "${QUIET:-0}" = 1 ]; then "$IE" "$@" > /dev/null; else "$IE" "$@"; fi; }

gate=()
if [ "$tier" = fast ] && [ "${FORCE:-0}" != 1 ] && [ "${BASELINE:-0}" != 1 ]; then
  gate=(--gate "$STATE_DIR/fingerprint")
fi

# A broken source is logged and skipped (fail soft); ranking/notify failures are real errors.
ie scrape "${sources[@]}" "${gate[@]}"
case $? in
  0) ;;
  3) echo "no change since last cycle; skipping (database left asleep)"; exit 0 ;;
  4) echo "every source failed (network?); skipping this cycle" >&2; exit 1 ;;
  *) echo "scrape failed; continuing with stored jobs" >&2 ;;
esac
ie rank --fast --only-unscored --min-score "$MIN_SCORE" || exit 1
if [ "${BASELINE:-0}" = "1" ]; then
  ie notify --baseline --since-minutes 525600 --min-score "$MIN_SCORE" || exit 1
else
  ie notify --since-minutes "$SINCE_MINUTES" --min-score "$MIN_SCORE" || exit 1
fi
exit 0
