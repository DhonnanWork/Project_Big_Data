-- =========================================================================
-- BRONZE: raw, append-only landing zone.
-- One row per article exactly as the crawler saw it. Nothing is cleaned here,
-- so a parsing bug downstream can always be replayed from this layer.
-- =========================================================================

CREATE TABLE IF NOT EXISTS crawl_run (
    run_id             text PRIMARY KEY,
    started_at         timestamptz NOT NULL DEFAULT now(),
    finished_at        timestamptz,
    urls_found         integer     NOT NULL DEFAULT 0,
    articles_fetched   integer     NOT NULL DEFAULT 0,
    articles_skipped   integer     NOT NULL DEFAULT 0,
    government_hits    integer     NOT NULL DEFAULT 0,
    status             text,
    notes              text
);

CREATE TABLE IF NOT EXISTS articles_raw (
    id             bigserial PRIMARY KEY,
    run_id         text NOT NULL,
    url            text NOT NULL,
    url_hash       char(64) NOT NULL UNIQUE,
    article_id     text,
    title          text,
    category       text,
    author         text,
    published_date text,
    content        text,
    body_chars     integer,
    is_government  boolean,
    source         text,
    crawled_at     timestamptz,
    ingested_at    timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_articles_raw_run
    ON articles_raw (run_id);
CREATE INDEX IF NOT EXISTS idx_articles_raw_gov
    ON articles_raw (is_government);
CREATE INDEX IF NOT EXISTS idx_articles_raw_ingested
    ON articles_raw (ingested_at DESC);
