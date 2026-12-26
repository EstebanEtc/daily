import { useCallback, useRef, useState } from "react";

export interface Toast {
  id: number;
  message: string;
  kind: "info" | "error";
}

/** Ephemeral notifications (errors stay twice as long). */
export function useToasts(durationMs = 5000) {
  const [toasts, setToasts] = useState<Toast[]>([]);
  const nextId = useRef(1);

  const dismiss = useCallback((id: number) => setToasts((current) => current.filter((toast) => toast.id !== id)), []);

  const push = useCallback(
    (message: string, kind: Toast["kind"] = "info") => {
      const id = nextId.current++;
      setToasts((current) => [...current, { id, message, kind }]);
      window.setTimeout(() => dismiss(id), kind === "error" ? durationMs * 2 : durationMs);
    },
    [dismiss, durationMs],
  );

  return { toasts, push, dismiss };
}
