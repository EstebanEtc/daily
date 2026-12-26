import { useEffect } from "react";
import type { ArticleOut, DiscoverItem } from "../api/types";
import { formatRelative, plural, sourceLabel } from "../lib/format";

interface ArticleListProps {
  items: (ArticleOut | DiscoverItem)[];
  selectedId: number | null;
  status: "loading" | "ready" | "error";
  error: string | null;
  hasMore: boolean;
  loadingMore: boolean;
  moreError: string | null;
  emptyMessage: string;
  onSelect: (id: number) => void;
  onLoadMore: () => void;
  onRetry: () => void;
}

export function ArticleList(props: ArticleListProps) {
  const { items, selectedId, status, error, hasMore, loadingMore, moreError, emptyMessage, onSelect, onLoadMore, onRetry } = props;

  useEffect(() => {
    if (selectedId !== null) document.getElementById(`article-${selectedId}`)?.scrollIntoView?.({ block: "nearest" });
  }, [selectedId]);

  if (status === "error") {
    return (
      <div className="list-state" role="alert">
        <p>{error}</p>
        <button type="button" onClick={onRetry}>Retry</button>
      </div>
    );
  }
  if (status === "loading") return <div className="list-state" role="status">Loading…</div>;
  if (items.length === 0) return <div className="list-state">{emptyMessage}</div>;

  return (
    <>
      <ul className="articles" aria-label="Articles">
        {items.map((article) => {
          const categoryLabel = "category_label" in article ? article.category_label : null;
          const hasOverride = "has_override" in article ? article.has_override : false;
          return (
            <li key={article.id}>
              <button
                type="button"
                id={`article-${article.id}`}
                className="item"
                data-read={article.is_read}
                aria-current={article.id === selectedId ? "true" : undefined}
                onClick={() => onSelect(article.id)}
              >
                <span className="item-title">
                  {!article.is_read && <span className="dot" role="img" aria-label="unread" />}
                  {/* Explicit spaces so the button's accessible name ("unread Title Source · date") doesn't run together. */}
                  {" "}{article.title}
                </span>{" "}
                <span className="item-meta">
                  {sourceLabel(article.sources)} · {formatRelative(article.published_at ?? article.first_seen_at)}
                  {article.is_favorite && <span className="star" role="img" aria-label="favorite"> ★</span>}
                  {categoryLabel && <span className="tag"> · {categoryLabel}</span>}
                  {hasOverride && <span className="tag override"> · Manual</span>}
                  {article.duplicates_count > 0 && (
                    <span className="dups"> · {plural(article.duplicates_count, "similar article", "similar articles")}</span>
                  )}
                </span>
              </button>
            </li>
          );
        })}
      </ul>
      {hasMore && (
        <div className="more">
          {moreError && <p role="alert">{moreError}</p>}
          <button type="button" onClick={onLoadMore} disabled={loadingMore}>
            {loadingMore ? "Loading…" : "Load more"}
          </button>
        </div>
      )}
    </>
  );
}
