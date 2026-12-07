# Database snapshots

`pg_dump` snapshots of the running stack, taken with `docker compose up` healthy.
Plain SQL, gzip-compressed, `--no-owner --no-privileges` so they restore as any
user.

| File | Database | Container | Contents |
|---|---|---|---|
| `bronze.sql.gz` | `bronze` | `tvone-bronze` (:5001) | `articles_raw` (1235), `crawl_run` (17) |
| `silver.sql.gz` | `silver` | `tvone-silver` (:5002) | `articles` (1235), `entities` (4619), `quotes` (2549) |
| `gold.sql.gz` | `gold` | `tvone-gold` (:5003) | 11 marts/dims/facts (actor ranking, network, topics, daily volume) |
| `airflow_metadata.sql.gz` | `airflow` | `project-postgres-1` | Airflow metadata: DAG versions and run history |

## Restore

Schemas are created by `sql/*_ddl.sql` on a fresh `docker compose up`, so the
snapshots are drop-in replacements for "re-crawl and re-run the DAG":

```bash
gunzip -c sql/dump/bronze.sql.gz \
  | docker exec -i -e PGPASSWORD=l1admin tvone-bronze psql -U l1 -d bronze

gunzip -c sql/dump/silver.sql.gz \
  | docker exec -i -e PGPASSWORD=l2admin tvone-silver psql -U l2 -d silver

gunzip -c sql/dump/gold.sql.gz \
  | docker exec -i -e PGPASSWORD=l3admin tvone-gold psql -U l3 -d gold

gunzip -c sql/dump/airflow_metadata.sql.gz \
  | docker exec -i -e PGPASSWORD=airflow project-postgres-1 psql -U airflow -d airflow
```

Restoring into an already-populated database duplicates rows — drop and recreate
the volume first (`docker compose down -v`) if you want an exact copy.

## Regenerate

```bash
docker exec -e PGPASSWORD=l1admin tvone-bronze pg_dump -U l1 -d bronze \
  --no-owner --no-privileges | gzip -9 > sql/dump/bronze.sql.gz
```
