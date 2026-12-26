-- 0003_evaluation.sql: incremental AI evaluation (phase 4)

-- Hash of the evaluated text (title + description sent to the model): if the source corrects the article,
-- the hash changes and the evaluation becomes stale.
ALTER TABLE ai_evaluations ADD COLUMN input_hash TEXT;
CREATE INDEX idx_evaluations_article_status ON ai_evaluations(article_id, status);

-- Evaluation tracking: number of articles to process (progress denominator) and non-fatal note
-- (e.g. "evaluation skipped: Ollama unreachable" after a successful collection).
ALTER TABLE pipeline_runs ADD COLUMN articles_to_evaluate INTEGER NOT NULL DEFAULT 0;
ALTER TABLE pipeline_runs ADD COLUMN note TEXT;

-- Effective values, version 2. Rules:
--   * a manual override always beats the AI;
--   * "not relevant" (manual) also removes the article from DAILY, unless explicitly forced into DAILY;
--   * a DAILY article is always relevant.
-- Added columns: evaluated_at, override_updated_at (selection history).
DROP VIEW v_article_effective;
CREATE VIEW v_article_effective AS
SELECT
    t.article_id,
    t.category_key,
    t.daily,
    CASE WHEN t.daily = 1 THEN 1 WHEN t.o_relevant IS NOT NULL THEN t.o_relevant ELSE COALESCE(t.e_relevant, 0) END AS relevant,
    t.relevance_score, t.importance_score, t.reason,
    t.has_override, t.is_read, t.is_favorite, t.evaluated_at, t.override_updated_at
FROM (
    SELECT
        a.id AS article_id,
        COALESCE(o.category_key, e.category_key) AS category_key,
        CASE WHEN o.daily IS NOT NULL THEN o.daily
             WHEN o.relevant = 0 THEN 0
             ELSE COALESCE(e.daily, 0) END AS daily,
        o.relevant AS o_relevant,
        e.relevant AS e_relevant,
        e.relevance_score, e.importance_score, e.reason,
        (o.article_id IS NOT NULL) AS has_override,
        COALESCE(s.is_read, 0) AS is_read,
        COALESCE(s.is_favorite, 0) AS is_favorite,
        e.created_at AS evaluated_at,
        o.updated_at AS override_updated_at
    FROM articles a
    LEFT JOIN ai_evaluations e ON e.article_id = a.id AND e.is_current = 1 AND e.status = 'ok'
    LEFT JOIN article_overrides o ON o.article_id = a.id
    LEFT JOIN article_state s ON s.article_id = a.id
) AS t;
