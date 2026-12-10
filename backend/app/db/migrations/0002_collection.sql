-- 0002_collection.sql : colonnes nécessaires à la collecte RSS (phase 2)

-- Titre normalisé (sans accents, casse ni ponctuation) : sert à repérer rapidement
-- les articles qui portent le même titre dans des flux différents.
ALTER TABLE articles ADD COLUMN title_key TEXT;

-- Image fournie par le flux (miniature), quand elle existe. Optionnelle.
ALTER TABLE articles ADD COLUMN image_url TEXT;

CREATE INDEX idx_articles_title_key ON articles(title_key);
