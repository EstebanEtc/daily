import { useEffect, useMemo, useState } from "react";
import { api } from "../api/client";
import type { CategoryCount, DiscoverDay, DiscoverItem } from "../api/types";
import { discoverKey, type Route } from "../lib/route";
import { usePagedArticles } from "./usePagedArticles";

/** Paginated DISCOVER list + topic counts and selection history by day. */
export function useDiscover(route: Route, version: number, pageSize = 50, categoriesTick = 0) {
  const enabled = route.page === "discover";
  const filter = discoverKey(route);
  const query = useMemo(
    () => ({
      category: route.category, selectedOn: route.selectedOn, sourceId: route.sourceId,
      period: route.period, unread: route.unread, favorites: route.favorites, q: route.q, limit: pageSize,
    }),
    [filter, pageSize],
  );

  const list = usePagedArticles<DiscoverItem>(
    filter,
    version,
    (cursor, signal) => api.discover({ ...query, cursor }, signal),
    enabled,
  );

  const [categories, setCategories] = useState<CategoryCount[]>([]);
  const [days, setDays] = useState<DiscoverDay[]>([]);

  useEffect(() => {
    if (!enabled) return;
    let cancelled = false;
    const controller = new AbortController();
    const filters = { sourceId: route.sourceId, period: route.period, unread: route.unread, favorites: route.favorites };
    Promise.all([api.discoverCategories(filters, controller.signal), api.discoverDays(30, controller.signal)])
      .then(([cats, dayList]) => {
        if (cancelled || controller.signal.aborted) return;
        setCategories(cats);
        setDays(dayList);
      })
      .catch(() => undefined);
    return () => {
      cancelled = true;
      controller.abort();
    };
  }, [enabled, route.sourceId, route.period, route.unread, route.favorites, version, categoriesTick]);

  return { ...list, categories, days };
}
