"""Daily Airflow DAG: ingest -> rank -> digest.

Airflow 3 ships SQLAlchemy 1.4, which is incompatible with the app's SQLAlchemy 2.0,
so the app runs in its own isolated venv (built by Dockerfile.airflow) and the DAG
shells out to the same CLI commands a human runs.
"""

from __future__ import annotations

import pendulum
from airflow.sdk import DAG

try:  # Airflow 3 ships operators in the bundled "standard" provider.
    from airflow.providers.standard.operators.bash import BashOperator
except Exception:  # pragma: no cover - older layout fallback
    from airflow.operators.bash import BashOperator  # type: ignore[no-redef]

APP = "/opt/app-venv/bin/internship-engine"

with DAG(
    dag_id="internship_engine_daily",
    schedule="0 6 * * *",
    start_date=pendulum.datetime(2026, 1, 1, tz="UTC"),
    catchup=False,
    max_active_runs=1,
    tags=["internship-engine"],
) as dag:
    ingest = BashOperator(task_id="ingest", bash_command=f"{APP} scrape")
    rank = BashOperator(task_id="rank", bash_command=f"{APP} rank")
    digest = BashOperator(task_id="digest", bash_command=f"{APP} digest")

    ingest >> rank >> digest
