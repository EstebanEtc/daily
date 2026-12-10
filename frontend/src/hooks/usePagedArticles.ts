import { useCallback, useEffect, useRef, useState } from "react";
import type { ArticleOut } from "../api/types";
import { errorMessage } from "../lib/errors";

export interface PagedState<T extends ArticleOut> {
  items: T[];
  nextCursor: string | null;
  status: "loading" | "ready" | "error";
  error: string | null;
  loadingMore: boolean;
  moreError: string | null;
}

export interface PageResult<T extends ArticleOut> {
  items: T[];
  next_cursor: string | null;
}

/**
 * Liste paginée par curseur, partagée entre FEED et DISCOVER.
 *
 * - Un changement de filtre repart de zéro (liste vidée) ; un changement de ``version``
 *   recharge en gardant la liste affichée jusqu'à l'arrivée des nouvelles données.
 * - Si ``enabled`` vaut false (autre onglet actif), aucune requête n'est lancée.
 */
export function usePagedArticles<T extends ArticleOut>(
  filter: string,
  version: number,
  fetchPage: (cursor: string | null, signal?: AbortSignal) => Promise<PageResult<T>>,
  enabled = true,
) {
  const [state, setState] = useState<PagedState<T>>({
    items: [], nextCursor: null, status: "loading", error: null, loadingMore: false, moreError: null,
  });
  const lastFilter = useRef<string | null>(null);
  const generation = useRef(0);
  const stateRef = useRef(state);
  stateRef.current = state;
  const fetchRef = useRef(fetchPage);
  fetchRef.current = fetchPage;

  useEffect(() => {
    if (!enabled) return;
    const controller = new AbortController();
    const sameFilter = lastFilter.current === filter;
    lastFilter.current = filter;
    generation.current += 1;
    setState((previous) => ({
      items: sameFilter ? previous.items : [],
      nextCursor: sameFilter ? previous.nextCursor : null,
      status: sameFilter && previous.items.length > 0 ? "ready" : "loading",
      error: null,
      loadingMore: false,
      moreError: null,
    }));
    fetchRef
      .current(null, controller.signal)
      .then((page) =>
        setState({ items: page.items, nextCursor: page.next_cursor, status: "ready", error: null, loadingMore: false, moreError: null }),
      )
      .catch((error) => {
        if (controller.signal.aborted) return;
        setState((previous) => ({ ...previous, status: "error", error: errorMessage(error) }));
      });
    return () => controller.abort();
  }, [filter, version, enabled]);

  const loadMore = useCallback(async () => {
    const current = stateRef.current;
    if (!current.nextCursor || current.loadingMore || current.status !== "ready") return;
    const started = generation.current;
    setState((previous) => ({ ...previous, loadingMore: true, moreError: null }));
    try {
      const page = await fetchRef.current(current.nextCursor);
      if (started !== generation.current) return;
      setState((previous) => ({
        ...previous,
        items: [...previous.items, ...page.items.filter((item) => !previous.items.some((known) => known.id === item.id))],
        nextCursor: page.next_cursor,
        loadingMore: false,
      }));
    } catch (error) {
      if (started !== generation.current) return;
      setState((previous) => ({ ...previous, loadingMore: false, moreError: errorMessage(error) }));
    }
  }, []);

  const patchItem = useCallback((id: number, patch: Partial<T>) => {
    setState((previous) => ({
      ...previous,
      items: previous.items.map((item) => (item.id === id ? { ...item, ...patch } : item)),
    }));
  }, []);

  return { ...state, loadMore, patchItem };
}
