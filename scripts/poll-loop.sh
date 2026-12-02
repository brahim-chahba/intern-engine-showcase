#!/usr/bin/env bash
# Long-running poller (the Docker container's entrypoint): bootstrap once, then
# `poll.sh fast` every POLL_SECONDS and `poll.sh full` every FULL_SECONDS.
#
# Env: POLL_SECONDS (default 300), FULL_SECONDS (default 3600: aggregator API quotas are
# shared with the cloud poller), STATE_DIR (default
# .poll-state; a Docker volume in the container), plus everything poll.sh reads.
set -uo pipefail
cd "$(dirname "$0")/.."
POLL_SECONDS="${POLL_SECONDS:-300}"
FULL_SECONDS="${FULL_SECONDS:-3600}"
export STATE_DIR="${STATE_DIR:-.poll-state}"
IE="${IE:-internship-engine}"
mkdir -p "$STATE_DIR"
# POLL_LOG: also append all output to this file (rotated at 5 MB), e.g. on a host-visible
# mount so the poller can be checked without Docker access.
if [ -n "${POLL_LOG:-}" ]; then exec > >(tee -a "$POLL_LOG") 2>&1; fi
rotate_log() {
  if [ -n "${POLL_LOG:-}" ] && [ "$(stat -c%s "$POLL_LOG" 2>/dev/null || echo 0)" -gt 5000000 ]; then
    cp "$POLL_LOG" "$POLL_LOG.1" && : > "$POLL_LOG"
  fi
}
echo "poller started $(date -u +%FT%TZ)"

until "$IE" init-db; do echo "init-db failed (network/DB?); retrying in 60s" >&2; sleep 60; done

# First start on a NEW database: mark the existing backlog as seen instead of sending it.
# SKIP_BASELINE=1 when the database was already baselined by another poller (e.g. moving the
# poller into its own container), so no due alert is swallowed.
if [ "${SKIP_BASELINE:-0}" = 1 ]; then touch "$STATE_DIR/baselined"; fi
if [ ! -f "$STATE_DIR/baselined" ]; then
  until BASELINE=1 bash scripts/poll.sh full; do echo "baseline failed; retrying in 60s" >&2; sleep 60; done
  touch "$STATE_DIR/baselined"
fi

last_full=$(date +%s)
pause="$POLL_SECONDS"
while true; do
  sleep "$pause"
  if (( $(date +%s) - last_full >= FULL_SECONDS )); then
    bash scripts/poll.sh full && last_full=$(date +%s)
  else
    bash scripts/poll.sh fast
  fi
  # A failed cycle (network down, e.g. just after the PC wakes) retries after 1 minute.
  if [ $? -eq 0 ]; then pause="$POLL_SECONDS"; else pause="${RETRY_SECONDS:-60}"; fi
  date -u +%FT%TZ > "$STATE_DIR/heartbeat"
  rotate_log
done
