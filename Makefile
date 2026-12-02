# Internship Engine — task runner (CLAUDE.md §11).
# On Windows without `make`, run the commands under each target directly.
.PHONY: up down install fmt lint typecheck test check migrate scrape rank tailor digest serve

up:            ## bring up Postgres + Airflow
	docker compose up -d

down:          ## tear the stack down
	docker compose down

install:       ## install the package + dev toolchain
	python -m pip install -e ".[dev]"

fmt:           ## auto-format + autofix lint
	ruff format src tests
	ruff check --fix src tests

lint:          ## lint + format check
	ruff check src tests
	ruff format --check src tests

typecheck:     ## strict type check
	mypy

test:          ## run the test suite with coverage gate
	pytest

check: lint typecheck test  ## the full gate: ruff + mypy + pytest

migrate:       ## apply DB migrations to head
	alembic upgrade head

scrape:        ## ingest postings from all sources
	internship-engine scrape

rank:          ## score jobs and print the shortlist
	internship-engine rank

tailor:        ## tailor the CV for a job: make tailor JOB=123
	internship-engine tailor --job $(JOB)

digest:        ## render today's digest
	internship-engine digest

serve:         ## serve the read-only control panel at http://127.0.0.1:8000
	internship-engine serve
