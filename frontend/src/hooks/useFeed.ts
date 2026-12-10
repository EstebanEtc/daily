import { useMemo } from "react";
import { api } from "../api/client";
import type { ArticleOut } from "../api/types";
import { feedKey, type Route } from "../lib/route";
import { usePagedArticles, type PagedState } from "./usePagedArticles";

export type FeedState = PagedState<ArticleOut>;

/** Liste paginée des articles FEED pour une route. */
export function useFeed(route: Route, version: number, pageSize = 50) {
  const filter = feedKey(route);
  const query = useMemo(
    () => ({
      sourceId: route.sourceId, folderId: route.folderId, category: route.category, status: route.status,
      unread: route.unread, favorites: route.favorites, period: route.period,
      q: route.q, includeDuplicates: route.duplicates, limit: pageSize,
    }),
    [filter, pageSize],
  );

  return usePagedArticles<ArticleOut>(
    filter,
    version,
    (cursor, signal) => api.articles({ ...query, cursor }, signal),
    route.page === "feed",
  );
}
