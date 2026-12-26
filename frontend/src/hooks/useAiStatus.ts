import { useCallback, useEffect, useState } from "react";
import { api } from "../api/client";
import type { AiStatus } from "../api/types";

/** Ollama status and count of recent articles pending evaluation. */
export function useAiStatus() {
  const [aiStatus, setAiStatus] = useState<AiStatus | null>(null);

  const refresh = useCallback(async () => {
    try {
      setAiStatus(await api.aiStatus());
    } catch {
      /* if the API doesn't respond, keep status discreet without blocking the UI */
    }
  }, []);

  useEffect(() => {
    void refresh();
  }, [refresh]);

  return { aiStatus, refresh };
}
