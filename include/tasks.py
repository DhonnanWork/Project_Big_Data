"""The seven DAG tasks, as plain functions.

Keeping them out of the DAG file means each stage can be run by hand:

    PYTHONPATH=include RUN_MODE=host BRONZE_PORT=5001 python3 -m tasks crawl

Layers talk to each other through the warehouse, not through function return
values, so a task can be retried without rerunning its upstream. Because the
three tiers are separate databases, bronze -> silver -> gold movement happens
in Python rather than in SQL (no foreign data wrapper to maintain).
"""

from __future__ import annotations

import json
import logging
import os
from datetime import datetime, timezone

import cleaner
import config
import crawler
import db
import ner
import quotes as quote_extractor
import topics as topic_model

log = logging.getLogger(__name__)


# --------------------------------------------------------------------------
# helpers
# --------------------------------------------------------------------------
def current_run_id() -> str:
    return os.environ.get(config.RUN_ID_ENV) or datetime.now(
        timezone.utc
    ).strftime("%Y%m%dT%H%M%S")


def _staging_payload(run_id: str) -> dict:
    path = config.STAGING_DIR / f"crawl_{run_id}.json"
    if not path.exists():
        raise FileNotFoundError(f"no staging file for run {run_id}: {path}")
    return json.loads(path.read_text(encoding="utf-8"))


def _ensure_ddl() -> None:
    for tier in ("bronze", "silver", "gold"):
        db.execute_script(tier, config.SQL_DIR / f"{tier}_ddl.sql")


# --------------------------------------------------------------------------
# 1. crawl
# --------------------------------------------------------------------------
def crawl(**context) -> dict:
    run_id = _run_id_from(context)
    _ensure_ddl()

    known = {
        row[0]
        for row in db.query("bronze", "SELECT url_hash FROM articles_raw")
    }
    log.info("bronze already holds %d URLs", len(known))

    result = crawler.crawl(run_id=run_id, known_hashes=known)
    stats = result.as_dict()
    log.info("crawl finished: %s", stats)
    return stats


# --------------------------------------------------------------------------
# 2. load bronze
# --------------------------------------------------------------------------
def load_bronze(**context) -> dict:
    run_id = _run_id_from(context)
    _ensure_ddl()
    payload = _staging_payload(run_id)
    records = payload["records"]
    stats = payload["stats"]

    rows = [
        (
            run_id,
            rec["url"],
            crawler.url_hash(rec["url"]),
            rec.get("article_id"),
            rec.get("title"),
            rec.get("category"),
            rec.get("author"),
            rec.get("published_date"),
            rec.get("content"),
            rec.get("body_chars"),
            rec.get("is_government"),
            config.BASE_URL,
            rec.get("crawled_at"),
        )
        for rec in records
    ]

    written = db.insert_rows(
        "bronze",
        """
        INSERT INTO articles_raw
            (run_id, url, url_hash, article_id, title, category, author,
             published_date, content, body_chars, is_government, source,
             crawled_at)
        VALUES %s
        ON CONFLICT (url_hash) DO NOTHING
        """,
        rows,
    )

    db.execute(
        "bronze",
        """
        INSERT INTO crawl_run
            (run_id, finished_at, urls_found, articles_fetched,
             articles_skipped, government_hits, status, notes)
        VALUES (%s, now(), %s, %s, %s, %s, %s, %s)
        ON CONFLICT (run_id) DO UPDATE SET
            finished_at = now(),
            urls_found = EXCLUDED.urls_found,
            articles_fetched = EXCLUDED.articles_fetched,
            articles_skipped = EXCLUDED.articles_skipped,
            government_hits = EXCLUDED.government_hits,
            status = EXCLUDED.status,
            notes = EXCLUDED.notes
        """,
        (
            run_id,
            stats.get("urls_found", 0),
            stats.get("articles_fetched", 0),
            stats.get("articles_skipped", 0),
            stats.get("government_hits", 0),
            stats.get("status", "ok"),
            " | ".join(stats.get("notes", [])[:20]),
        ),
    )

    total = db.scalar("bronze", "SELECT count(*) FROM articles_raw")
    log.info("bronze: inserted %d rows for run %s (total %d)", written, run_id, total)
    return {"inserted": written, "bronze_total": total}


# --------------------------------------------------------------------------
# 3. build silver
# --------------------------------------------------------------------------
def build_silver(**context) -> dict:
    run_id = _run_id_from(context)
    _ensure_ddl()
    raw_rows = db.fetch_dicts(
        "bronze",
        """
        SELECT url, title, category, author, published_date, content,
               is_government, crawled_at, body_chars
        FROM articles_raw
        WHERE run_id = %s
        """,
        (run_id,),
    )
    if not raw_rows:
        log.warning("no bronze rows for run %s", run_id)
        return {"articles": 0, "skipped": 0}

    cleaned, skipped = [], 0
    for raw in raw_rows:
        row = cleaner.clean_record(raw)
        if row["word_count"] < 40:
            skipped += 1
            continue
        cleaned.append(row)

    written = db.insert_rows(
        "silver",
        """
        INSERT INTO articles
            (url_hash, url, title, category, author, published_at, content,
             content_hash, word_count, is_government, run_id)
        VALUES %s
        ON CONFLICT (url_hash) DO UPDATE SET
            title = EXCLUDED.title,
            category = EXCLUDED.category,
            author = EXCLUDED.author,
            published_at = EXCLUDED.published_at,
            content = EXCLUDED.content,
            content_hash = EXCLUDED.content_hash,
            word_count = EXCLUDED.word_count,
            is_government = EXCLUDED.is_government,
            run_id = EXCLUDED.run_id,
            processed_at = now()
        """,
        [
            (
                r["url_hash"], r["url"], r["title"], r["category"],
                r["author"], r["published_at"], r["content"],
                r["content_hash"], r["word_count"], r["is_government"],
                run_id,
            )
            for r in cleaned
        ],
    )

    total = db.scalar("silver", "SELECT count(*) FROM articles")
    log.info("silver: upserted %d articles (skipped %d), total %d",
             written, skipped, total)
    return {"articles": written, "skipped": skipped, "silver_total": total}


def _silver_articles(only_run: str | None = None) -> list[dict]:
    sql = """
        SELECT id, url, title, content, is_government, published_at, run_id
        FROM articles
    """
    params: tuple = ()
    if only_run:
        sql += " WHERE run_id = %s"
        params = (only_run,)
    return db.fetch_dicts("silver", sql, params)


def _document(row: dict) -> str:
    return f"{row['title']}\n{row['content']}"


def _scope(run_id: str) -> str | None:
    """Which articles to re-extract.

    Normally only the current run, so a nightly DAG touches just its own
    batch. `REPROCESS_ALL=1` rebuilds entities and quotes for the whole corpus,
    which is what you want after changing the extractor itself.
    """
    return None if os.environ.get("REPROCESS_ALL") else run_id


# --------------------------------------------------------------------------
# 4. entities
# --------------------------------------------------------------------------
def extract_entities(**context) -> dict:
    run_id = _run_id_from(context)
    rows = _silver_articles(only_run=_scope(run_id))
    total = 0

    for row in rows:
        entities = ner.extract(_document(row))
        if not entities:
            continue
        with db.connect("silver") as conn:
            with conn.cursor() as cur:
                cur.execute("DELETE FROM entities WHERE article_id = %s", (row["id"],))
                for ent in entities:
                    cur.execute(
                        """
                        INSERT INTO entities
                            (article_id, entity_text, entity_canonical,
                             entity_type, method, char_start, char_end)
                        VALUES (%s, %s, %s, %s, %s, %s, %s)
                        ON CONFLICT (article_id, entity_canonical, entity_type)
                        DO NOTHING
                        """,
                        (
                            row["id"], ent.text, ent.canonical, ent.type,
                            ent.method, ent.start, ent.end,
                        ),
                    )
        total += len(entities)

    log.info("entities: extracted %d spans across %d articles", total, len(rows))
    return {"articles": len(rows), "entities": total}


# --------------------------------------------------------------------------
# 5. quotes
# --------------------------------------------------------------------------
def extract_quotes(**context) -> dict:
    run_id = _run_id_from(context)
    rows = _silver_articles(only_run=_scope(run_id))
    stored = 0
    resolved = 0

    for row in rows:
        text = _document(row)
        entities = ner.extract(text)
        found = quote_extractor.extract(text, entities)
        if not found:
            continue
        affiliation = ner.affiliations(text, entities)

        with db.connect("silver") as conn:
            with conn.cursor() as cur:
                cur.execute("DELETE FROM quotes WHERE article_id = %s", (row["id"],))
                for q in found:
                    cur.execute(
                        """
                        INSERT INTO quotes
                            (article_id, quote_text, reporting_verb, speaker_name,
                             speaker_org, method, char_start, char_end)
                        VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                        ON CONFLICT (article_id, char_start) DO NOTHING
                        """,
                        (
                            row["id"], q.text, q.verb, q.speaker,
                            affiliation.get(q.speaker or ""), q.method,
                            q.start, q.end,
                        ),
                    )
                    stored += 1
                    if q.speaker:
                        resolved += 1

    log.info("quotes: stored %d (%d with a speaker)", stored, resolved)
    return {"quotes": stored, "with_speaker": resolved}


# --------------------------------------------------------------------------
# 6. gold
# --------------------------------------------------------------------------
def _canonicalise_people(names: set[str]) -> dict[str, str]:
    """Merge short mentions into full names where that is unambiguous.

    News copy introduces "Prabowo Subianto" and then says "Prabowo" for the rest
    of the article. Left alone those become two different actors, which splits
    the ranking and doubles a node in the network graph. A single-token name is
    folded into the one longer name that starts with it; if two or more longer
    names share the token ("Budi" under both "Budi Gunawan" and "Budi Santoso")
    it is left as its own actor rather than guessed.
    """
    by_first_token: dict[str, list[str]] = {}
    for name in names:
        by_first_token.setdefault(name.split()[0].lower(), []).append(name)

    from gazetteer import PERSON_SEEDS

    mapping: dict[str, str] = {}
    for name in names:
        tokens = name.split()
        if len(tokens) != 1:
            continue
        candidates = [
            other
            for other in by_first_token.get(tokens[0].lower(), [])
            if other != name and other.lower().startswith(name.lower())
        ]
        if len(candidates) > 1:
            # Several longer names start with this token. If exactly one of
            # them is a curated seed name, that is the real person and the
            # rest are headline debris ("Prabowo Lihat Barang Bukti").
            seeded = [other for other in candidates if other in PERSON_SEEDS]
            if len(seeded) == 1:
                candidates = seeded
        if len(candidates) == 1:
            mapping[name] = candidates[0]
    return mapping


def build_gold(**context) -> dict:
    """Rebuild the whole star schema from silver. Cheap at this corpus size.

    Only government-flagged articles enter gold. Silver keeps the whole
    newspaper, which is what makes the keyword classifier auditable: if the
    flag is wrong, the dropped article is still there to be inspected.
    """
    _ensure_ddl()
    articles = db.fetch_dicts(
        "silver",
        """
        SELECT id, url, title, published_at, is_government
        FROM articles
        WHERE is_government
        """,
    )
    entities = db.fetch_dicts(
        "silver",
        """
        SELECT e.article_id, e.entity_canonical, e.entity_type, a.url,
               a.published_at
        FROM entities e
        JOIN articles a ON a.id = e.article_id
        WHERE a.is_government
        """,
    )
    quote_rows = db.fetch_dicts(
        "silver",
        """
        SELECT q.article_id, q.quote_text, q.reporting_verb, q.speaker_name,
               q.speaker_org, q.method, a.url, a.title, a.published_at
        FROM quotes q
        JOIN articles a ON a.id = q.article_id
        WHERE a.is_government
        """,
    )

    # Collapse "Prabowo" into "Prabowo Subianto" before the dimensions are
    # built, otherwise the same person appears twice in the ranking.
    person_names = {
        e["entity_canonical"] for e in entities if e["entity_type"] == "PER"
    } | {q["speaker_name"] for q in quote_rows if q["speaker_name"]}
    alias = _canonicalise_people(person_names)
    if alias:
        for ent in entities:
            if ent["entity_type"] == "PER":
                ent["entity_canonical"] = alias.get(
                    ent["entity_canonical"], ent["entity_canonical"]
                )
        for q in quote_rows:
            if q["speaker_name"]:
                q["speaker_name"] = alias.get(q["speaker_name"], q["speaker_name"])

    # --- affiliations ----------------------------------------------------
    # A person's institution is the one their name keeps company with across
    # the corpus. Quote-level affiliation is precise but only exists for
    # articles that yielded a usable quote; article-level co-occurrence covers
    # the rest, which is what makes the network graph worth drawing.
    from collections import Counter, defaultdict

    cooc: dict[str, Counter] = defaultdict(Counter)
    by_article: dict[str, tuple[set, set]] = {}
    for ent in entities:
        people, orgs = by_article.setdefault(ent["url"], (set(), set()))
        if ent["entity_type"] == "PER":
            people.add(ent["entity_canonical"])
        elif ent["entity_type"] == "ORG":
            orgs.add(ent["entity_canonical"])
    for people, orgs in by_article.values():
        for person in people:
            for org in orgs:
                cooc[person][org] += 1

    def inferred_org(person: str) -> str | None:
        """Institution the person keeps company with, if evidence repeats.

        A single article that mentions both a person and an institution is
        weak evidence - it produces nonsense like "Donald Trump - Parlemen".
        Requiring the pair to recur filters most of that out and leaves the
        affiliations that the corpus actually supports.
        """
        counter = cooc.get(person)
        if not counter:
            return None
        org, count = counter.most_common(1)[0]
        return org if count >= 2 else None

    # --- actors ----------------------------------------------------------
    actors: dict[tuple[str, str], dict] = {}
    for ent in entities:
        if ent["entity_type"] not in ("PER", "ORG"):
            continue
        key = (ent["entity_canonical"], ent["entity_type"])
        entry = actors.setdefault(
            key,
            {"org": None, "first": None, "last": None, "articles": set()},
        )
        if ent["entity_type"] == "PER" and entry["org"] is None:
            entry["org"] = inferred_org(ent["entity_canonical"])
        entry["articles"].add(ent["url"])
        date = ent["published_at"]
        if date:
            if entry["first"] is None or date < entry["first"]:
                entry["first"] = date
            if entry["last"] is None or date > entry["last"]:
                entry["last"] = date

    for q in quote_rows:
        if q["speaker_name"]:
            key = (q["speaker_name"], "PER")
            entry = actors.setdefault(
                key, {"org": None, "first": None, "last": None, "articles": set()}
            )
            if q["speaker_org"]:
                # A quote-level affiliation is explicit evidence, so it wins
                # over the co-occurrence guess.
                entry["org"] = q["speaker_org"]
            entry["articles"].add(q["url"])

    with db.connect("gold") as conn:
        with conn.cursor() as cur:
            cur.execute("""
                TRUNCATE fact_quote, fact_mention, mart_actor_ranking,
                         mart_actor_org_network, mart_daily_volume, dim_actor
                RESTART IDENTITY CASCADE
            """)

            actor_ids: dict[tuple[str, str], int] = {}
            for (name, kind), meta in actors.items():
                cur.execute(
                    """
                    INSERT INTO dim_actor
                        (actor_name, actor_type, primary_org, first_seen, last_seen)
                    VALUES (%s, %s, %s, %s, %s)
                    RETURNING actor_id
                    """,
                    (
                        name, kind, meta["org"],
                        meta["first"].date() if meta["first"] else None,
                        meta["last"].date() if meta["last"] else None,
                    ),
                )
                actor_ids[(name, kind)] = cur.fetchone()[0]

            # --- fact_quote -------------------------------------------------
            for q in quote_rows:
                actor_id = actor_ids.get((q["speaker_name"], "PER")) if q["speaker_name"] else None
                cur.execute(
                    """
                    INSERT INTO fact_quote
                        (actor_id, article_url, article_title, quote_text,
                         reporting_verb, method, published_at)
                    VALUES (%s, %s, %s, %s, %s, %s, %s)
                    """,
                    (
                        actor_id, q["url"], q["title"], q["quote_text"],
                        q["reporting_verb"], q["method"], q["published_at"],
                    ),
                )

            # --- fact_mention ----------------------------------------------
            published_by_url = {
                a["url"]: a["published_at"] for a in articles
            }
            for (name, kind), meta in actors.items():
                actor_id = actor_ids[(name, kind)]
                for url in meta["articles"]:
                    cur.execute(
                        """
                        INSERT INTO fact_mention
                            (actor_id, article_url, published_at, mention_count)
                        VALUES (%s, %s, %s, 1)
                        ON CONFLICT DO NOTHING
                        """,
                        (actor_id, url, published_by_url.get(url)),
                    )

            # --- marts ------------------------------------------------------
            cur.execute("""
                INSERT INTO mart_actor_ranking
                    (actor_id, actor_name, actor_type, primary_org,
                     quote_count, article_count, rank_quotes, rank_articles)
                SELECT d.actor_id, d.actor_name, d.actor_type, d.primary_org,
                       COALESCE(q.cnt, 0), COALESCE(m.cnt, 0),
                       RANK() OVER (ORDER BY COALESCE(q.cnt, 0) DESC),
                       RANK() OVER (ORDER BY COALESCE(m.cnt, 0) DESC)
                FROM dim_actor d
                LEFT JOIN (
                    SELECT actor_id, count(*) AS cnt
                    FROM fact_quote WHERE actor_id IS NOT NULL
                    GROUP BY actor_id
                ) q ON q.actor_id = d.actor_id
                LEFT JOIN (
                    SELECT actor_id, count(*) AS cnt
                    FROM fact_mention GROUP BY actor_id
                ) m ON m.actor_id = d.actor_id
            """)

            cur.execute("""
                INSERT INTO mart_actor_org_network
                    (source_actor, target_org, actor_type, weight)
                SELECT actor_name, primary_org, actor_type, 1
                FROM dim_actor
                WHERE primary_org IS NOT NULL AND primary_org <> actor_name
                ON CONFLICT DO NOTHING
            """)

            # Daily volume is computed from the silver snapshot in Python, not
            # in SQL, because silver lives in a different database.
            daily: dict = {}
            for article in articles:
                day = article["published_at"].date() if article["published_at"] else None
                if day is None:
                    continue
                bucket = daily.setdefault(day, [0, 0, 0])
                bucket[0] += 1
                bucket[1] += 1 if article["is_government"] else 0
            for q in quote_rows:
                day = q["published_at"].date() if q["published_at"] else None
                if day is not None and day in daily:
                    daily[day][2] += 1

            for day, (articles_n, gov_n, quotes_n) in daily.items():
                cur.execute(
                    """
                    INSERT INTO mart_daily_volume
                        (published_date, article_count, government_count, quote_count)
                    VALUES (%s, %s, %s, %s)
                    """,
                    (day, articles_n, gov_n, quotes_n),
                )

    counts = {
        "actors": db.scalar("gold", "SELECT count(*) FROM dim_actor"),
        "quotes": db.scalar("gold", "SELECT count(*) FROM fact_quote"),
        "mentions": db.scalar("gold", "SELECT count(*) FROM fact_mention"),
        "aliases_merged": len(alias),
    }
    log.info("gold rebuilt: %s", counts)
    return counts


# --------------------------------------------------------------------------
# 7. build_topics
# --------------------------------------------------------------------------
def build_topics(**context) -> dict:
    """Fit LDA over the government articles and write the topic marts.

    Runs after build_gold because the actor-topic mart joins the fresh
    dim_actor - a topic table pointing at actor ids from the previous run
    would be worse than no topic table.
    """
    _ensure_ddl()
    articles = db.fetch_dicts(
        "silver",
        """
        SELECT url, title, content, published_at
        FROM articles
        WHERE is_government
        """,
    )
    model = topic_model.fit(articles)
    total = sum(model.article_counts) or 1

    with db.connect("gold") as conn:
        with conn.cursor() as cur:
            cur.execute("""
                TRUNCATE mart_topic_term, mart_topic_summary,
                         mart_topic_article, mart_topic_actor, mart_topic_model
            """)

            # The sweep is kept on purpose: it shows the curve was flat, which
            # is why k is a configured choice and not an argmax.
            for candidate, coherence in sorted(model.scores.items()):
                cur.execute(
                    """
                    INSERT INTO mart_topic_model
                        (k, coherence, spread, chosen, doc_count, vocab_size,
                         largest_share)
                    VALUES (%s, %s, %s, %s, %s, %s, %s)
                    """,
                    (
                        candidate, coherence,
                        model.spreads.get(candidate, 0.0),
                        candidate == model.k,
                        model.doc_count, model.vocab_size,
                        model.largest.get(candidate, 0.0),
                    ),
                )

            for topic_id, (label, terms) in enumerate(zip(model.labels, model.terms)):
                count = model.article_counts[topic_id]
                cur.execute(
                    """
                    INSERT INTO mart_topic_summary
                        (topic_id, label, top_terms, article_count, share)
                    VALUES (%s, %s, %s, %s, %s)
                    """,
                    (
                        topic_id, label,
                        ", ".join(term for term, _ in terms),
                        count, round(count / total, 4),
                    ),
                )
                for rank, (term, weight) in enumerate(terms, 1):
                    cur.execute(
                        """
                        INSERT INTO mart_topic_term
                            (topic_id, rank, term, weight)
                        VALUES (%s, %s, %s, %s)
                        """,
                        (topic_id, rank, term, weight),
                    )

            for row in model.article_topics:
                published = row["published_at"]
                cur.execute(
                    """
                    INSERT INTO mart_topic_article
                        (article_url, article_title, published_date,
                         topic_id, weight)
                    VALUES (%s, %s, %s, %s, %s)
                    """,
                    (
                        row["url"], row["title"],
                        published.date() if published else None,
                        row["topic"], row["weight"],
                    ),
                )

            # Who appears in each topic. Mentions rather than quotes, so an
            # actor does not need to have said anything to be counted.
            cur.execute("""
                INSERT INTO mart_topic_actor
                    (topic_id, actor_id, actor_name, actor_type, article_count)
                SELECT t.topic_id, a.actor_id, a.actor_name, a.actor_type,
                       count(DISTINCT m.article_url)
                FROM mart_topic_article t
                JOIN fact_mention m ON m.article_url = t.article_url
                JOIN dim_actor a ON a.actor_id = m.actor_id
                GROUP BY t.topic_id, a.actor_id, a.actor_name, a.actor_type
            """)

    counts = {
        "topics": model.k,
        "modeled_articles": len(model.article_topics),
        "coherence": model.coherence,
        "vocab_size": model.vocab_size,
    }
    log.info("topics built: %s", counts)
    return counts


# --------------------------------------------------------------------------
# 8. validate
# --------------------------------------------------------------------------
def validate(**context) -> dict:
    """Fail the run loudly if a layer came out empty or inconsistent."""
    summary = {
        "bronze_articles": db.scalar("bronze", "SELECT count(*) FROM articles_raw") or 0,
        "silver_articles": db.scalar("silver", "SELECT count(*) FROM articles") or 0,
        "silver_entities": db.scalar("silver", "SELECT count(*) FROM entities") or 0,
        "silver_quotes": db.scalar("silver", "SELECT count(*) FROM quotes") or 0,
        "gold_actors": db.scalar("gold", "SELECT count(*) FROM dim_actor") or 0,
        "gold_quotes": db.scalar("gold", "SELECT count(*) FROM fact_quote") or 0,
        "gold_topics": db.scalar("gold", "SELECT count(*) FROM mart_topic_summary") or 0,
    }
    problems = []
    if summary["silver_articles"] == 0:
        problems.append("silver has no articles")
    if summary["silver_quotes"] == 0:
        problems.append("no quotes were extracted")
    if summary["gold_actors"] == 0:
        problems.append("gold has no actors")
    if summary["gold_topics"] == 0:
        problems.append("topic model produced no topics")
    if problems:
        raise ValueError("; ".join(problems))
    log.info("validation ok: %s", summary)
    return summary


# --------------------------------------------------------------------------
# plumbing
# --------------------------------------------------------------------------
def _run_id_from(context) -> str:
    """Prefer the Airflow run id, fall back to the environment."""
    if context:
        dag_run = context.get("dag_run")
        if dag_run is not None and getattr(dag_run, "run_id", None):
            return dag_run.run_id
        if context.get("run_id"):
            return context["run_id"]
    return current_run_id()


if __name__ == "__main__":
    import sys

    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    stage = sys.argv[1] if len(sys.argv) > 1 else ""
    fn = {
        "crawl": crawl,
        "bronze": load_bronze,
        "silver": build_silver,
        "entities": extract_entities,
        "quotes": extract_quotes,
        "gold": build_gold,
        "validate": validate,
    }.get(stage)
    if fn is None:
        raise SystemExit(f"usage: python3 -m tasks <{'|'.join(['crawl','bronze','silver','entities','quotes','gold','validate'])}>")
    print(fn())
