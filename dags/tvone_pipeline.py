"""DAG: tvOneNews public-official mapping.

Eight tasks across four layers. Written as a single DAG because the stages are
strictly sequential in practice - there is no useful work to schedule in
parallel until the transformer NER layer exists, and one DAG keeps the lineage
readable in the graph view.

        crawl_tvone
             |
        load_bronze
             |
        build_silver
          /       \
  extract_entities  extract_quotes
          \       /
         build_gold
             |
        build_topics
             |
          validate
"""

from __future__ import annotations

import pendulum
from airflow import DAG
from airflow.operators.python import PythonOperator

import tasks as pipeline

DAG_ID = "tvone_actor_mapping"

with DAG(
    dag_id=DAG_ID,
    description="Crawl tvOneNews -> bronze/silver/gold -> actor + quote marts",
    schedule="0 3 * * *",  # daily at 03:00 WIB, after the news day closes
    start_date=pendulum.datetime(2026, 11, 1, tz="Asia/Jakarta"),
    catchup=False,
    max_active_runs=1,
    default_args={
        "retries": 2,
        "retry_delay": pendulum.duration(minutes=5),
        "owner": "kelompok-7",
    },
    tags=["tvone", "big-data", "kelompok-7"],
    doc_md=__doc__,
) as dag:

    crawl_tvone = PythonOperator(
        task_id="crawl_tvone",
        python_callable=pipeline.crawl,
        execution_timeout=pendulum.duration(hours=2),
    )

    load_bronze = PythonOperator(
        task_id="load_bronze",
        python_callable=pipeline.load_bronze,
    )

    build_silver = PythonOperator(
        task_id="build_silver",
        python_callable=pipeline.build_silver,
    )

    extract_entities = PythonOperator(
        task_id="extract_entities",
        python_callable=pipeline.extract_entities,
    )

    extract_quotes = PythonOperator(
        task_id="extract_quotes",
        python_callable=pipeline.extract_quotes,
    )

    build_gold = PythonOperator(
        task_id="build_gold",
        python_callable=pipeline.build_gold,
    )

    build_topics = PythonOperator(
        task_id="build_topics",
        python_callable=pipeline.build_topics,
    )

    validate = PythonOperator(
        task_id="validate",
        python_callable=pipeline.validate,
    )

    crawl_tvone >> load_bronze >> build_silver
    build_silver >> [extract_entities, extract_quotes] >> build_gold
    build_gold >> build_topics >> validate
