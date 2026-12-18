# Database snapshots

`pg_dump` snapshots of the running stack, taken with `docker compose up` healthy.
Plain SQL, gzip-compressed, `--no-owner --no-privileges` so they restore as any
user.

| File | Database | Container | Contents |
|---|---|---|---|
| `bronze.sql.gz` | `bronze` | `tvone-bronze` (:5001) | `articles_raw` (2036), `crawl_run` (29) |
| `silver.sql.gz` | `silver` | `tvone-silver` (:5002) | `articles` (2036), `entities` (7719), `quotes` (4102) |
| `gold.sql.gz` | `gold` | `tvone-gold` (:5003) | 12 tabel: 1168 aktor, 2926 kutipan, 2036 sentimen artikel, ranking, network, topics, daily volume |
| `airflow_metadata.sql.gz` | `airflow` | `project-postgres-1` | Airflow metadata: DAG versions and run history |

`fact_article_sentiment` di gold diisi oleh `notebooks/sentiment_per_article.ipynb`
(bukan DAG), tapi barisnya ikut tersimpan di sini supaya hasilnya tidak perlu
dihitung ulang di mesin lain.

## Restore

Schemas are created by `sql/*_ddl.sql` on a fresh `docker compose up`, so the
snapshots are drop-in replacements for "re-crawl and re-run the DAG":

Cara paling pendek, karena `sql/` sudah di-mount read-only ke tiap container
database di `/sql` (tidak perlu gzip di host, jalan sama di Linux dan Windows):

```bash
docker compose exec -T bronze sh -c 'gunzip -c /sql/dump/bronze.sql.gz | psql -U l1 -d bronze -q'
docker compose exec -T silver sh -c 'gunzip -c /sql/dump/silver.sql.gz | psql -U l2 -d silver -q'
docker compose exec -T gold   sh -c 'gunzip -c /sql/dump/gold.sql.gz | psql -U l3 -d gold -q'
```

Atau lewat host:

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
