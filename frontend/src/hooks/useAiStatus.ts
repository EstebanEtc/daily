import { useCallback, useEffect, useRef, useState } from "react";
import { api } from "../api/client";
import type { AiStatus } from "../api/types";

/** Ollama status and count of recent articles pending evaluation. */
export function useAiStatus() {
  const [aiStatus, setAiStatus] = useState<AiStatus | null>(null);
  const seqRef = useRef(0);
  const controllerRef = useRef<AbortController | null>(null);

  const refresh = useCallback(async () => {
    const seq = ++seqRef.current;
    controllerRef.current?.abort();
    const controller = new AbortController();
    controllerRef.current = controller;
    try {
      const next = await api.aiStatus(controller.signal);
      if (seq !== seqRef.current || controller.signal.aborted) return;
      setAiStatus(next);
    } catch {
      /* if the API doesn't respond, keep status discreet without blocking the UI */
    }
  }, []);

  useEffect(() => {
    void refresh();
    return () => {
      controllerRef.current?.abort();
    };
  }, [refresh]);

  return { aiStatus, refresh };
}
