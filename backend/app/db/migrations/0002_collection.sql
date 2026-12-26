-- 0002_collection.sql: columns required for RSS collection (phase 2)

-- Normalized title (no accents, case, or punctuation): used to quickly spot
-- articles sharing the same title across different feeds.
ALTER TABLE articles ADD COLUMN title_key TEXT;

-- Thumbnail image provided by the feed, when available. Optional.
ALTER TABLE articles ADD COLUMN image_url TEXT;

CREATE INDEX idx_articles_title_key ON articles(title_key);
