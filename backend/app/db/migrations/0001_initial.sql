-- 0001_initial.sql: DAILY data model (V1)
--
-- Conventions:
--   * All timestamps are UTC in ISO-8601 format "2026-11-22T07:30:00Z".
--   * Booleans = INTEGER 0/1.
--   * One article = ONE row in `articles`, regardless of how many feeds publish it.
--   * AI results (ai_evaluations), user overrides (article_overrides), and read/favorite
--     state (article_state) live in separate tables: re-evaluating or regenerating a
--     briefing never touches the other two.

-- ---------------------------------------------------------------- Sources

CREATE TABLE folders (
    id        INTEGER PRIMARY KEY,
    name      TEXT NOT NULL UNIQUE,
    position  INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE sources (
    id                    INTEGER PRIMARY KEY,
    name                  TEXT NOT NULL,
    feed_url              TEXT NOT NULL UNIQUE,
    site_url              TEXT,
    folder_id             INTEGER REFERENCES folders(id) ON DELETE SET NULL,
    language              TEXT,                         -- 'fr', 'en'...
    is_active             INTEGER NOT NULL DEFAULT 1,
    archived_at           TEXT,                         -- "delete" = archive
    etag                  TEXT,                         -- conditional GET
    last_modified         TEXT,
    last_fetched_at       TEXT,
    last_status           TEXT,
    consecutive_failures  INTEGER NOT NULL DEFAULT 0,
    created_at            TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now'))
);

-- ---------------------------------------------------------------- Runs

CREATE TABLE pipeline_runs (
    id                  INTEGER PRIMARY KEY,
    triggered_by        TEXT NOT NULL DEFAULT 'manual'
                        CHECK (triggered_by IN ('manual','scheduled')),
    status              TEXT NOT NULL DEFAULT 'running'
                        CHECK (status IN ('running','succeeded','failed','cancelled')),
    stage               TEXT,                           -- current stage (progress tracking)
    started_at          TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now')),
    finished_at         TEXT,
    feeds_total         INTEGER NOT NULL DEFAULT 0,
    feeds_failed        INTEGER NOT NULL DEFAULT 0,
    articles_new        INTEGER NOT NULL DEFAULT 0,
    articles_evaluated  INTEGER NOT NULL DEFAULT 0,
    articles_relevant   INTEGER NOT NULL DEFAULT 0,
    articles_daily      INTEGER NOT NULL DEFAULT 0,
    ollama_model        TEXT,
    prompt_version      TEXT,
    error               TEXT
);

CREATE TABLE fetch_logs (
    id           INTEGER PRIMARY KEY,
    run_id       INTEGER REFERENCES pipeline_runs(id) ON DELETE CASCADE,
    source_id    INTEGER NOT NULL REFERENCES sources(id),
    status       TEXT NOT NULL CHECK (status IN ('ok','not_modified','error')),
    http_status  INTEGER,
    new_articles INTEGER NOT NULL DEFAULT 0,
    error        TEXT,
    duration_ms  INTEGER,
    fetched_at   TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now'))
);

-- ---------------------------------------------------------------- Articles

-- A "story cluster" groups articles covering the same event.
-- Rule: the representative article is the most recently published (see v_article_representative).
CREATE TABLE story_clusters (
    id          INTEGER PRIMARY KEY,
    created_at  TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now'))
);

CREATE TABLE articles (
    id                INTEGER PRIMARY KEY,
    url_hash          TEXT NOT NULL UNIQUE,             -- sha256 of canonical URL
    canonical_url     TEXT NOT NULL,
    title             TEXT NOT NULL,                    -- original, never rewritten
    description       TEXT,                             -- original, as provided by the feed
    content_text      TEXT,                             -- extracted on demand only
    author            TEXT,
    language          TEXT,
    published_at      TEXT,                             -- UTC ISO-8601 (may be unknown)
    first_seen_at     TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now')),
    prefilter_status  TEXT NOT NULL DEFAULT 'pending'
                      CHECK (prefilter_status IN ('pending','passed','rejected')),
    prefilter_reason  TEXT,
    cluster_id        INTEGER REFERENCES story_clusters(id) ON DELETE SET NULL,
    dedup_method      TEXT CHECK (dedup_method IN ('url','title_exact','title_similar','embedding')),
    dedup_score       REAL                              -- similarity 0-1, for threshold recalibration
);

CREATE INDEX idx_articles_published ON articles(published_at DESC);
CREATE INDEX idx_articles_cluster   ON articles(cluster_id);
CREATE INDEX idx_articles_prefilter ON articles(prefilter_status);

-- The same article can arrive via multiple feeds (e.g., Nature): one row
-- in `articles`, multiple links here.
CREATE TABLE article_sources (
    article_id  INTEGER NOT NULL REFERENCES articles(id),
    source_id   INTEGER NOT NULL REFERENCES sources(id),
    guid        TEXT,
    seen_at     TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now')),
    PRIMARY KEY (article_id, source_id)
);
CREATE INDEX idx_article_sources_source ON article_sources(source_id);

-- ---------------------------------------------------------------- Categories

-- Populated from config/categories.toml (see app/db/seed.py).
-- daily_section NULL = topic without a DAILY section (visible in DISCOVER only).
CREATE TABLE categories (
    key            TEXT PRIMARY KEY,
    label          TEXT NOT NULL,
    position       INTEGER NOT NULL DEFAULT 0,
    daily_section  TEXT CHECK (daily_section IN
                   ('world','physics_mathematics','scientific_breakthroughs','something_different'))
);

-- ---------------------------------------------------------------- AI results

CREATE TABLE editorial_profiles (
    id          INTEGER PRIMARY KEY,
    version     INTEGER NOT NULL UNIQUE,
    content     TEXT NOT NULL,                          -- user interests injected into prompt
    is_active   INTEGER NOT NULL DEFAULT 0,
    created_at  TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now'))
);

-- Full history: a re-evaluation inserts a new row and clears is_current on the old one.
CREATE TABLE ai_evaluations (
    id                INTEGER PRIMARY KEY,
    article_id        INTEGER NOT NULL REFERENCES articles(id),
    run_id            INTEGER REFERENCES pipeline_runs(id) ON DELETE SET NULL,
    model             TEXT NOT NULL,
    prompt_version    TEXT NOT NULL,
    profile_version   INTEGER,
    status            TEXT NOT NULL CHECK (status IN ('ok','invalid_json','error')),
    category_key      TEXT REFERENCES categories(key),
    relevance_score   INTEGER CHECK (relevance_score  BETWEEN 0 AND 10),
    importance_score  INTEGER CHECK (importance_score BETWEEN 0 AND 10),
    relevant          INTEGER,                          -- computed by the application
    daily             INTEGER,                          --   (scores + settings.toml thresholds)
    reason            TEXT,                             -- short editorial justification
    raw_response      TEXT,                             -- raw model response, preserved
    error             TEXT,
    attempts          INTEGER NOT NULL DEFAULT 1,
    latency_ms        INTEGER,
    is_current        INTEGER NOT NULL DEFAULT 1,
    created_at        TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now'))
);
CREATE UNIQUE INDEX one_current_evaluation ON ai_evaluations(article_id) WHERE is_current = 1;
CREATE INDEX idx_evaluations_created ON ai_evaluations(created_at DESC);

-- ---------------------------------------------------------------- User decisions

-- NULL = "no manual override, follow the AI". Never overwritten by a re-evaluation.
CREATE TABLE article_overrides (
    article_id    INTEGER PRIMARY KEY REFERENCES articles(id),
    relevant      INTEGER,
    daily         INTEGER,
    category_key  TEXT REFERENCES categories(key),
    updated_at    TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now'))
);

CREATE TABLE article_state (
    article_id    INTEGER PRIMARY KEY REFERENCES articles(id),
    is_read       INTEGER NOT NULL DEFAULT 0,
    read_at       TEXT,
    is_favorite   INTEGER NOT NULL DEFAULT 0,
    favorited_at  TEXT
);

-- ---------------------------------------------------------------- DAILY issues

CREATE TABLE daily_issues (
    id            INTEGER PRIMARY KEY,
    issue_date    TEXT NOT NULL,                        -- 'YYYY-MM-DD' (local issue date)
    revision      INTEGER NOT NULL DEFAULT 1,
    run_id        INTEGER REFERENCES pipeline_runs(id) ON DELETE SET NULL,
    html_path     TEXT,
    exported_path TEXT,
    generated_at  TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now')),
    UNIQUE (issue_date, revision)
);

-- Frozen snapshot: re-evaluating an article later never modifies an older issue.
CREATE TABLE daily_issue_items (
    issue_id         INTEGER NOT NULL REFERENCES daily_issues(id) ON DELETE CASCADE,
    article_id       INTEGER NOT NULL REFERENCES articles(id),
    section          TEXT NOT NULL CHECK (section IN
                     ('world','physics_mathematics','scientific_breakthroughs','something_different')),
    rank             INTEGER NOT NULL,
    reason_snapshot  TEXT,
    PRIMARY KEY (issue_id, article_id)
);

-- ---------------------------------------------------------------- UI-editable settings

CREATE TABLE app_settings (
    key         TEXT PRIMARY KEY,
    value       TEXT NOT NULL,
    updated_at  TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now'))
);

-- ---------------------------------------------------------------- Full-text search (FTS5)

CREATE VIRTUAL TABLE articles_fts USING fts5(
    title, description, content_text,
    content='articles', content_rowid='id',
    tokenize='unicode61 remove_diacritics 2'
);

CREATE TRIGGER articles_fts_insert AFTER INSERT ON articles BEGIN
    INSERT INTO articles_fts(rowid, title, description, content_text)
    VALUES (new.id, new.title, new.description, new.content_text);
END;

CREATE TRIGGER articles_fts_delete AFTER DELETE ON articles BEGIN
    INSERT INTO articles_fts(articles_fts, rowid, title, description, content_text)
    VALUES ('delete', old.id, old.title, old.description, old.content_text);
END;

CREATE TRIGGER articles_fts_update AFTER UPDATE OF title, description, content_text ON articles BEGIN
    INSERT INTO articles_fts(articles_fts, rowid, title, description, content_text)
    VALUES ('delete', old.id, old.title, old.description, old.content_text);
    INSERT INTO articles_fts(rowid, title, description, content_text)
    VALUES (new.id, new.title, new.description, new.content_text);
END;

-- ---------------------------------------------------------------- Views

-- Topic representative = most recently published article (tie-breaker: highest id).
-- An article without a cluster is its own representative.
CREATE VIEW v_article_representative AS
SELECT a.id AS article_id
FROM articles a
WHERE a.cluster_id IS NULL
   OR a.id = (
        SELECT b.id FROM articles b
        WHERE b.cluster_id = a.cluster_id
        ORDER BY COALESCE(b.published_at, b.first_seen_at) DESC, b.id DESC
        LIMIT 1
   );

-- Effective values: manual override if present, otherwise current AI result.
-- An article selected for DAILY is always considered relevant.
CREATE VIEW v_article_effective AS
SELECT
    a.id AS article_id,
    COALESCE(o.category_key, e.category_key)  AS category_key,
    COALESCE(o.daily, e.daily, 0)             AS daily,
    CASE WHEN COALESCE(o.daily, e.daily, 0) = 1 THEN 1
         ELSE COALESCE(o.relevant, e.relevant, 0) END AS relevant,
    e.relevance_score, e.importance_score, e.reason,
    (o.article_id IS NOT NULL)                AS has_override,
    COALESCE(s.is_read, 0)                    AS is_read,
    COALESCE(s.is_favorite, 0)                AS is_favorite
FROM articles a
LEFT JOIN ai_evaluations e ON e.article_id = a.id AND e.is_current = 1 AND e.status = 'ok'
LEFT JOIN article_overrides o ON o.article_id = a.id
LEFT JOIN article_state s ON s.article_id = a.id;
