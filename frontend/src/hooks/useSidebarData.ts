import { useCallback, useEffect, useState } from "react";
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

  const refresh = useCallback(async () => {
    try {
      const [counts, folders, sources, categories] = await Promise.all([
        api.counts(), api.folders(), api.sources(), api.categories(),
      ]);
      setData({ counts, folders, sources, categories, error: null, loaded: true });
    } catch (error) {
      setData((previous) => ({ ...previous, error: errorMessage(error), loaded: true }));
    }
  }, []);

  /** Counts only (after a read/unread toggle): lighter than a full reload. */
  const refreshCounts = useCallback(async () => {
    try {
      const counts = await api.counts();
      setData((previous) => ({ ...previous, counts }));
    } catch {
      /* counts will refresh on the next action */
    }
  }, []);

  useEffect(() => {
    void refresh();
  }, [refresh]);

  return { ...data, refresh, refreshCounts };
}
