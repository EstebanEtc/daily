-- Performance indexes for feed sorting, deduplication window, and recent queries.
CREATE INDEX IF NOT EXISTS idx_articles_sort_date ON articles (COALESCE(published_at, first_seen_at) DESC, id DESC);
CREATE INDEX IF NOT EXISTS idx_articles_first_seen ON articles (first_seen_at DESC);
