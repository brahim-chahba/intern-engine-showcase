# Internship alert poller: core dependencies + jobspy (scrape extra), no ML.
FROM python:3.11-slim

RUN apt-get update \
    && apt-get install -y --no-install-recommends curl \
    && rm -rf /var/lib/apt/lists/* \
    && useradd --create-home --uid 10001 poller \
    && mkdir -p /state && chown poller /state

WORKDIR /app
COPY pyproject.toml README.md ./
COPY src ./src
# Editable install: compose mounts src/, scripts/, sql/, config/ and cv/ from the checkout,
# so code and config always match; rebuild only when dependencies change.
# Long timeout + retries: a slow PyPI index otherwise fails as "from versions: none".
# jobspy (scrape extra) powers the LinkedIn/Indeed scrapers.
RUN pip install --no-cache-dir --default-timeout=120 --retries 10 -e ".[scrape]"
COPY sql ./sql
COPY scripts ./scripts
COPY config ./config
COPY cv ./cv

# IE_HOME makes config/, cv/ and sql/ resolve under /app; STATE_DIR keeps the change fingerprint
# and the "baselined" marker on a volume so restarts don't re-baseline.
ENV IE_HOME=/app STATE_DIR=/state PYTHONUNBUFFERED=1
USER poller
VOLUME ["/state"]
# Run through bash: a Windows checkout may drop the executable bit.
CMD ["bash", "scripts/poll-loop.sh"]
