import { useState } from "react";
import type { ArticleDetail, ArticleOut, CategoryOut, OverridePut } from "../api/types";
import { formatFull, formatRelative, isSafeUrl, sourceLabel } from "../lib/format";

interface ArticleReaderProps {
  article: ArticleOut | null;
  detail: ArticleDetail | null;
  categories: CategoryOut[];
  ollamaReady: boolean;
  evaluationBusy?: boolean;
  onOpen: () => void;
  onToggleRead: () => void;
  onToggleFavorite: () => void;
  onOverride: (patch: OverridePut) => void;
  onResetOverride: () => void;
  onReevaluate: () => void;
  onBack: () => void;
}

const SECTION_LABELS: Record<string, string> = {
  world: "World",
  physics_mathematics: "Physics & Mathematics",
  scientific_breakthroughs: "Scientific Breakthroughs",
  something_different: "Something Different",
};

export function ArticleReader({
  article, detail, categories, ollamaReady, evaluationBusy = false,
  onOpen, onToggleRead, onToggleFavorite, onOverride, onResetOverride, onReevaluate, onBack,
}: ArticleReaderProps) {
  const [brokenImage, setBrokenImage] = useState<string | null>(null);

  if (!article) {
    return (
      <div className="reader empty">
        <p>Sélectionnez un article pour lire sa description.</p>
        <p className="hint">Raccourcis : <kbd>j</kbd> / <kbd>k</kbd> naviguer · <kbd>m</kbd> lu · <kbd>s</kbd> favori · <kbd>o</kbd> ouvrir · <kbd>/</kbd> rechercher</p>
      </div>
    );
  }

  const when = article.published_at ?? article.first_seen_at;
  const showImage = isSafeUrl(article.image_url) && brokenImage !== article.image_url;
  const currentDetail = detail?.id === article.id ? detail : null;
  const duplicates = currentDetail?.duplicates ?? [];
  const evaluation = currentDetail?.evaluation ?? null;

  return (
    <article className="reader" aria-label="Article sélectionné">
      <button type="button" className="back" onClick={onBack}>← Retour à la liste</button>
      <h1>{article.title}</h1>
      <p className="meta">
        {article.sources.map((source) => source.name).join(", ") || sourceLabel(article.sources)}
        {" · "}
        <time dateTime={when} title={formatFull(when)}>{formatRelative(when)}</time>
        {article.author ? ` · ${article.author}` : ""}
      </p>

      {showImage && (
        <img
          className="cover"
          src={article.image_url!}
          alt=""
          loading="lazy"
          referrerPolicy="no-referrer"
          onError={() => setBrokenImage(article.image_url)}
        />
      )}

      <p className="description">{article.description ?? "Aucune description fournie par la source."}</p>

      <div className="actions">
        <button type="button" className="primary" onClick={onOpen}>Ouvrir l'article</button>
        <button type="button" aria-pressed={article.is_favorite} onClick={onToggleFavorite}>
          {article.is_favorite ? "★ Retirer des favoris" : "☆ Ajouter aux favoris"}
        </button>
        <button type="button" onClick={onToggleRead}>
          {article.is_read ? "Marquer comme non lu" : "Marquer comme lu"}
        </button>
      </div>

      {evaluation && (
        <section className="evaluation" aria-label="Pourquoi cet article ?">
          <h2>Pourquoi cet article ?</h2>

          <div className="eval-summary">
            <span className="eval-pill" data-relevant={evaluation.relevant}>
              {evaluation.relevant ? "Pertinent (DISCOVER)" : "Hors sélection"}
            </span>
            {evaluation.daily && <span className="eval-pill daily">Important (DAILY)</span>}
            {evaluation.category_label && (
              <span className="eval-pill">
                {evaluation.category_label}
                {evaluation.daily_section ? ` · ${SECTION_LABELS[evaluation.daily_section] ?? evaluation.daily_section}` : ""}
              </span>
            )}
            {evaluation.override && <span className="eval-pill override">Décision manuelle</span>}
          </div>

          {evaluation.prefilter_status === "rejected" && (
            <p className="meta">
              Écarté par le préfiltre{evaluation.prefilter_reason ? ` (${evaluation.prefilter_reason})` : ""}.
            </p>
          )}

          {evaluation.ai ? (
            <>
              {evaluation.ai.reason && <p className="eval-reason">{evaluation.ai.reason}</p>}
              <p className="meta">
                Pertinence {evaluation.ai.relevance_score}/10 · Importance {evaluation.ai.importance_score}/10 · {evaluation.ai.model}
              </p>
            </>
          ) : (
            !evaluation.override && evaluation.prefilter_status !== "rejected" && (
              <p className="meta">Pas encore évalué par l'IA.</p>
            )
          )}

          <div className="eval-controls">
            <button
              type="button"
              className="chip"
              aria-pressed={evaluation.relevant}
              disabled={evaluationBusy}
              onClick={() =>
                onOverride(
                  evaluation.relevant
                    ? { relevant: false, ...(evaluation.override?.daily ? { daily: false } : {}) }
                    : { relevant: true },
                )
              }
            >
              Pertinent
            </button>
            <button
              type="button"
              className="chip"
              aria-pressed={evaluation.daily}
              disabled={evaluationBusy}
              onClick={() => onOverride(evaluation.daily ? { daily: false } : { relevant: true, daily: true })}
            >
              Important (DAILY)
            </button>
            {categories.length > 0 && (
              <label className="eval-category">
                <span>Thème</span>
                <select
                  aria-label="Thème de l'article"
                  value={evaluation.category_key ?? ""}
                  disabled={evaluationBusy}
                  onChange={(event) => onOverride({ category_key: event.target.value || null })}
                >
                  <option value="">{evaluation.ai?.category_key ? "Thème de l'IA" : "Sans thème"}</option>
                  {categories.map((category) => (
                    <option key={category.key} value={category.key}>{category.label}</option>
                  ))}
                </select>
              </label>
            )}
            {evaluation.override && (
              <button type="button" disabled={evaluationBusy} onClick={onResetOverride}>
                Revenir à la décision de l'IA
              </button>
            )}
            <button
              type="button"
              disabled={!ollamaReady || evaluationBusy}
              title={ollamaReady ? undefined : "Ollama ou le modèle n'est pas disponible"}
              onClick={onReevaluate}
            >
              Réévaluer
            </button>
          </div>
        </section>
      )}

      {duplicates.length > 0 && (
        <section className="same-story" aria-label="Même sujet">
          <h2>Même sujet ({duplicates.length})</h2>
          <ul>
            {duplicates.map((duplicate) => (
              <li key={duplicate.id}>
                {isSafeUrl(duplicate.url) ? (
                  <a href={duplicate.url} target="_blank" rel="noopener noreferrer">{duplicate.title}</a>
                ) : (
                  duplicate.title
                )}
                <span className="meta"> — {sourceLabel(duplicate.sources)}, {formatRelative(duplicate.published_at)}</span>
              </li>
            ))}
          </ul>
        </section>
      )}
    </article>
  );
}
