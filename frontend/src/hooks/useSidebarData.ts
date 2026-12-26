import { useCallback, useEffect, useRef, useState } from "react";
import { api } from "../api/client";
import type { CategoryOut, Counts, FolderOut, SourceOut } from "../api/types";
import { errorMessage } from "../lib/errors";

interface SidebarData {
  counts: Counts | null;
  folders: FolderOut[];
  sources: SourceOut[];
  categories: CategoryOut[];
  error: string | null;
  loaded: boolean;
}

/** Global data: unread counts, folders, sources, and configured topics. */
export function useSidebarData() {
  const [data, setData] = useState<SidebarData>({
    counts: null, folders: [], sources: [], categories: [], error: null, loaded: false,
  });
  const refreshSeq = useRef(0);
  const countsSeq = useRef(0);
  const refreshController = useRef<AbortController | null>(null);
  const countsController = useRef<AbortController | null>(null);

  const refresh = useCallback(async () => {
    const seq = ++refreshSeq.current;
    refreshController.current?.abort();
    const controller = new AbortController();
    refreshController.current = controller;
    try {
      const [counts, folders, sources, categories] = await Promise.all([
        api.counts(controller.signal),
        api.folders(controller.signal),
        api.sources(false, controller.signal),
        api.categories(controller.signal),
      ]);
      if (seq !== refreshSeq.current || controller.signal.aborted) return;
      setData({ counts, folders, sources, categories, error: null, loaded: true });
    } catch (error) {
      if (seq !== refreshSeq.current || controller.signal.aborted) return;
      setData((previous) => ({ ...previous, error: errorMessage(error), loaded: true }));
    }
  }, []);

  /** Counts only (after a read/unread toggle): lighter than a full reload. */
  const refreshCounts = useCallback(async () => {
    const seq = ++countsSeq.current;
    countsController.current?.abort();
    const controller = new AbortController();
    countsController.current = controller;
    try {
      const counts = await api.counts(controller.signal);
      if (seq !== countsSeq.current || controller.signal.aborted) return;
      setData((previous) => ({ ...previous, counts }));
    } catch {
      /* counts will refresh on the next action */
    }
  }, []);

  useEffect(() => {
    void refresh();
    return () => {
      refreshController.current?.abort();
      countsController.current?.abort();
    };
  }, [refresh]);

  return { ...data, refresh, refreshCounts };
}
