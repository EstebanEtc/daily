import { useCallback, useEffect, useState } from "react";
import { api } from "../api/client";
import type { ArticleDetail, ArticleEvaluation } from "../api/types";

/** Article detail (topic duplicates and evaluation). Optional supplement: without it, the list still works. */
export function useArticleDetail(id: number | null, version = 0) {
  const [detail, setDetail] = useState<ArticleDetail | null>(null);

  useEffect(() => {
    if (id === null) {
      setDetail(null);
      return;
    }
    setDetail((current) => (current && current.id === id ? current : null));
    const controller = new AbortController();
    api
      .article(id, controller.signal)
      .then((next) => {
        if (!controller.signal.aborted) setDetail(next);
      })
      .catch(() => undefined);
    return () => controller.abort();
  }, [id, version]);

  const patchEvaluation = useCallback((articleId: number, evaluation: ArticleEvaluation) => {
    setDetail((current) => (current && current.id === articleId ? { ...current, evaluation } : current));
  }, []);

  return { detail, patchEvaluation };
}
