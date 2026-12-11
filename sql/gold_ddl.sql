-- =========================================================================
-- GOLD: the analytical model the dashboard reads.
-- Rebuilt on every run. A star schema around actors (people and
-- institutions) plus three pre-computed marts, so the dashboard does no
-- aggregation of its own.
-- =========================================================================

CREATE TABLE IF NOT EXISTS dim_actor (
    actor_id    bigserial PRIMARY KEY,
    actor_name  text NOT NULL,
    actor_type  text NOT NULL CHECK (actor_type IN ('PER', 'ORG')),
    primary_org text,
    first_seen  date,
    last_seen   date,
    UNIQUE (actor_name, actor_type)
);

CREATE TABLE IF NOT EXISTS fact_quote (
    quote_id       bigserial PRIMARY KEY,
    actor_id       bigint REFERENCES dim_actor (actor_id) ON DELETE CASCADE,
    article_url    text NOT NULL,
    article_title  text,
    quote_text     text NOT NULL,
    reporting_verb text,
    method         text,
    published_at   timestamptz
);

CREATE INDEX IF NOT EXISTS idx_fact_quote_actor
    ON fact_quote (actor_id);
CREATE INDEX IF NOT EXISTS idx_fact_quote_published
    ON fact_quote (published_at DESC);

CREATE TABLE IF NOT EXISTS fact_mention (
    actor_id    bigint NOT NULL REFERENCES dim_actor (actor_id) ON DELETE CASCADE,
    article_url text NOT NULL,
    published_at timestamptz,
    mention_count integer NOT NULL DEFAULT 1,
    PRIMARY KEY (actor_id, article_url)
);

CREATE TABLE IF NOT EXISTS mart_actor_ranking (
    actor_id     bigint PRIMARY KEY REFERENCES dim_actor (actor_id) ON DELETE CASCADE,
    actor_name   text NOT NULL,
    actor_type   text NOT NULL,
    primary_org  text,
    quote_count  integer NOT NULL DEFAULT 0,
    article_count integer NOT NULL DEFAULT 0,
    rank_quotes  integer,
    rank_articles integer
);

CREATE TABLE IF NOT EXISTS mart_actor_org_network (
    source_actor text NOT NULL,
    target_org   text NOT NULL,
    actor_type   text NOT NULL,
    weight       integer NOT NULL DEFAULT 1,
    PRIMARY KEY (source_actor, target_org)
);

CREATE TABLE IF NOT EXISTS mart_daily_volume (
    published_date date PRIMARY KEY,
    article_count  integer NOT NULL,
    government_count integer NOT NULL,
    quote_count    integer NOT NULL
);

-- -------------------------------------------------------------------------
-- Topic model (LDA over the government articles).
--
-- Gold keeps only the *result*: which article sits in which topic, the terms
-- that define each topic, and the k sweep that justified the choice. The
-- article text stays in silver - gold is not a document store.
-- -------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS mart_topic_model (
    k            integer PRIMARY KEY,
    coherence    double precision NOT NULL,
    spread       double precision NOT NULL,
    chosen       boolean NOT NULL DEFAULT false,
    doc_count    integer NOT NULL,
    vocab_size   integer NOT NULL,
    generated_at timestamptz NOT NULL DEFAULT now()
);

-- Added after the first version: coherence alone can be won by dumping the
-- corpus into one bucket, so the largest topic's share is stored next to it.
ALTER TABLE mart_topic_model
    ADD COLUMN IF NOT EXISTS largest_share double precision NOT NULL DEFAULT 0;

CREATE TABLE IF NOT EXISTS mart_topic_summary (
    topic_id      integer PRIMARY KEY,
    label         text NOT NULL,
    top_terms     text NOT NULL,
    article_count integer NOT NULL,
    share         numeric(5, 4) NOT NULL
);

CREATE TABLE IF NOT EXISTS mart_topic_term (
    topic_id integer NOT NULL,
    rank     integer NOT NULL,
    term     text NOT NULL,
    weight   double precision NOT NULL,
    PRIMARY KEY (topic_id, rank)
);

CREATE TABLE IF NOT EXISTS mart_topic_article (
    article_url    text PRIMARY KEY,
    article_title  text,
    published_date date,
    topic_id       integer NOT NULL,
    weight         double precision NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_topic_article_topic
    ON mart_topic_article (topic_id);

CREATE TABLE IF NOT EXISTS mart_topic_actor (
    topic_id      integer NOT NULL,
    actor_id      bigint NOT NULL REFERENCES dim_actor (actor_id) ON DELETE CASCADE,
    actor_name    text NOT NULL,
    actor_type    text NOT NULL,
    article_count integer NOT NULL,
    PRIMARY KEY (topic_id, actor_id)
);

-- Sentimen per artikel. Tabel ini tidak diisi oleh DAG: modelnya butuh PyTorch
-- dan bobot ~500 MB, sementara image scheduler sengaja hanya scikit-learn.
-- Yang mengisi adalah notebooks/sentiment_per_article.ipynb di laptop.
CREATE TABLE IF NOT EXISTS fact_article_sentiment (
    article_url    text PRIMARY KEY,
    article_title  text,
    published_date date,
    category       text,
    is_government  boolean NOT NULL,
    label          text NOT NULL,
    p_positive     numeric(5, 4) NOT NULL,
    p_neutral      numeric(5, 4) NOT NULL,
    p_negative     numeric(5, 4) NOT NULL,
    confidence     numeric(5, 4) NOT NULL,
    n_chunks       smallint NOT NULL,
    model          text NOT NULL,
    scored_at      timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_article_sentiment_label
    ON fact_article_sentiment (label);
