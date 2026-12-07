-- =========================================================================
-- SILVER: cleaned, normalised, entity-tagged articles.
-- This is the layer analysis runs against: text is normalised, dates are real
-- timestamps, and every article carries its extracted entities and quotes.
-- =========================================================================

CREATE TABLE IF NOT EXISTS articles (
    id             bigserial PRIMARY KEY,
    url_hash       char(64) NOT NULL UNIQUE,
    url            text NOT NULL,
    title          text,
    category       text,
    author         text,
    published_at   timestamptz,
    content        text,
    content_hash   char(64),
    word_count     integer,
    is_government  boolean NOT NULL DEFAULT false,
    run_id         text,
    processed_at   timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_articles_published
    ON articles (published_at DESC);
CREATE INDEX IF NOT EXISTS idx_articles_gov
    ON articles (is_government);
CREATE INDEX IF NOT EXISTS idx_articles_run
    ON articles (run_id);

CREATE TABLE IF NOT EXISTS entities (
    id               bigserial PRIMARY KEY,
    article_id       bigint NOT NULL REFERENCES articles (id) ON DELETE CASCADE,
    entity_text      text NOT NULL,
    entity_canonical text NOT NULL,
    entity_type      text NOT NULL CHECK (entity_type IN ('PER', 'ORG', 'LOC')),
    method           text,
    char_start       integer,
    char_end         integer,
    UNIQUE (article_id, entity_canonical, entity_type)
);

CREATE INDEX IF NOT EXISTS idx_entities_article
    ON entities (article_id);
CREATE INDEX IF NOT EXISTS idx_entities_type
    ON entities (entity_type, entity_canonical);

CREATE TABLE IF NOT EXISTS quotes (
    id             bigserial PRIMARY KEY,
    article_id     bigint NOT NULL REFERENCES articles (id) ON DELETE CASCADE,
    quote_text     text NOT NULL,
    reporting_verb text,
    speaker_name   text,
    speaker_org    text,
    method         text,
    char_start     integer,
    char_end       integer,
    UNIQUE (article_id, char_start)
);

CREATE INDEX IF NOT EXISTS idx_quotes_speaker
    ON quotes (speaker_name);
CREATE INDEX IF NOT EXISTS idx_quotes_article
    ON quotes (article_id);
