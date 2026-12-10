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

/** Données globales : compteurs de non lus, dossiers, sources et thèmes configurés. */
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

  /** Compteurs seulement (après un changement lu / non lu) : plus léger qu'un rechargement complet. */
  const refreshCounts = useCallback(async () => {
    try {
      const counts = await api.counts();
      setData((previous) => ({ ...previous, counts }));
    } catch {
      /* les compteurs se remettront à jour à la prochaine action */
    }
  }, []);

  useEffect(() => {
    void refresh();
  }, [refresh]);

  return { ...data, refresh, refreshCounts };
}
