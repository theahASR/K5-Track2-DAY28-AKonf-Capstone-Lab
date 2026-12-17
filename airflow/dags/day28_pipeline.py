from __future__ import annotations

import os
from datetime import datetime, timedelta, timezone

import requests
from airflow import DAG
from airflow.exceptions import AirflowException
from airflow.operators.python import PythonOperator, ShortCircuitOperator

PIPELINE_URL = os.getenv("PIPELINE_URL", "http://pipeline:8000")
PIPELINE_TOKEN = os.environ["PIPELINE_TOKEN"]


def call_step(step: str, **context):
    response = requests.post(
        f"{PIPELINE_URL}/steps/{step}",
        headers={"Authorization": f"Bearer {PIPELINE_TOKEN}"},
        json={"airflow_run_id": context["dag_run"].run_id},
        timeout=300,
    )
    if response.status_code == 422:
        raise AirflowException(f"Non-retryable data contract failure: {response.text}")
    response.raise_for_status()
    result = response.json()
    context["ti"].xcom_push(key=f"{step}_result", value=result)
    return result


def bronze_changed(**context) -> bool:
    return bool(call_step("bronze", **context).get("changed"))


def docs_bronze_changed(**context) -> bool:
    result = call_step("docs_bronze", **context)
    if result.get("changed"):
        return True
    # Re-run the idempotent Silver/contract/embed steps on the regular interval;
    # the Qdrant upsert is deterministic and doubles as a consistency repair.
    context["ti"].xcom_push(key="docs_bronze_result", value=result)
    return True


def invoke(step: str):
    def _call(**context):
        return call_step(step, **context)
    _call.__name__ = f"run_{step}"
    return _call


with DAG(
    dag_id="day28_cdc_to_gold",
    description="Postgres CDC -> Delta Bronze/Silver/Gold -> serving publish",
    start_date=datetime(2025, 1, 1, tzinfo=timezone.utc),
    schedule="* * * * *",
    catchup=False,
    max_active_runs=1,
    default_args={"owner": "day28", "retries": 2, "retry_delay": timedelta(seconds=15)},
    tags=["day28", "cdc", "lakehouse"],
) as data_dag:
    ingest = ShortCircuitOperator(task_id="cdc_to_bronze", python_callable=bronze_changed, retries=0)
    to_silver = PythonOperator(task_id="bronze_to_silver", python_callable=invoke("silver"))
    contract = PythonOperator(task_id="contract_check", python_callable=invoke("contract"), retries=0)
    to_gold = PythonOperator(task_id="silver_to_gold", python_callable=invoke("gold"))
    publish = PythonOperator(task_id="publish", python_callable=invoke("publish"))
    ingest >> to_silver >> contract >> to_gold >> publish


with DAG(
    dag_id="day28_policy_documents",
    description="Policy documents -> Delta Bronze/Silver/contract -> Qdrant embeddings",
    start_date=datetime(2025, 1, 1, tzinfo=timezone.utc),
    schedule="*/10 * * * *",
    catchup=False,
    max_active_runs=1,
    default_args={"owner": "day28", "retries": 2, "retry_delay": timedelta(seconds=15)},
    tags=["day28", "documents", "qdrant"],
) as docs_dag:
    docs_ingest = ShortCircuitOperator(task_id="docs_to_bronze", python_callable=docs_bronze_changed, retries=0)
    docs_silver = PythonOperator(task_id="docs_to_silver", python_callable=invoke("docs_silver"))
    docs_contract = PythonOperator(task_id="docs_contract_check", python_callable=invoke("docs_contract"), retries=0)
    docs_embed = PythonOperator(task_id="embed_and_upsert_qdrant", python_callable=invoke("docs_embed"))
    docs_ingest >> docs_silver >> docs_contract >> docs_embed
