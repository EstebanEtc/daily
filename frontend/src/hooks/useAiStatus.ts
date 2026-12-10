import { useCallback, useEffect, useState } from "react";
import { api } from "../api/client";
import type { AiStatus } from "../api/types";

/** État d'Ollama et nombre d'articles récents en attente d'évaluation. */
export function useAiStatus() {
  const [aiStatus, setAiStatus] = useState<AiStatus | null>(null);

  const refresh = useCallback(async () => {
    try {
      setAiStatus(await api.aiStatus());
    } catch {
      /* si l'API ne répond pas, l'état reste discret sans bloquer l'interface */
    }
  }, []);

  useEffect(() => {
    void refresh();
  }, [refresh]);

  return { aiStatus, refresh };
}
