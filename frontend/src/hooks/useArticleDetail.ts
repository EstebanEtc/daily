import { useCallback, useEffect, useState } from "react";
import { api } from "../api/client";
import type { ArticleDetail, ArticleEvaluation } from "../api/types";

/** Article detail (topic duplicates and evaluation). Optional supplement: without it, the list still works. */
export function useArticleDetail(id: number | null) {
  const [detail, setDetail] = useState<ArticleDetail | null>(null);

  useEffect(() => {
    setDetail(null);
    if (id === null) return;
    const controller = new AbortController();
    api
      .article(id, controller.signal)
      .then(setDetail)
      .catch(() => undefined);
    return () => controller.abort();
  }, [id]);

  const patchEvaluation = useCallback((articleId: number, evaluation: ArticleEvaluation) => {
    setDetail((current) => (current && current.id === articleId ? { ...current, evaluation } : current));
  }, []);

  return { detail, patchEvaluation };
}
