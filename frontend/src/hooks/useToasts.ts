import { useCallback, useEffect, useRef, useState } from "react";

export interface Toast {
  id: number;
  message: string;
  kind: "info" | "error";
}

const MAX_TOASTS = 5;

/** Ephemeral notifications (errors stay twice as long). */
export function useToasts(durationMs = 5000) {
  const [toasts, setToasts] = useState<Toast[]>([]);
  const nextId = useRef(1);
  const timers = useRef(new Map<number, number>());

  const dismiss = useCallback((id: number) => {
    const timer = timers.current.get(id);
    if (timer !== undefined) {
      window.clearTimeout(timer);
      timers.current.delete(id);
    }
    setToasts((current) => current.filter((toast) => toast.id !== id));
  }, []);

  const push = useCallback(
    (message: string, kind: Toast["kind"] = "info") => {
      const id = nextId.current++;
      setToasts((current) => {
        const next = [...current, { id, message, kind }];
        if (next.length > MAX_TOASTS) {
          const evicted = next.slice(0, next.length - MAX_TOASTS);
          for (const toast of evicted) {
            const timer = timers.current.get(toast.id);
            if (timer !== undefined) {
              window.clearTimeout(timer);
              timers.current.delete(toast.id);
            }
          }
          return next.slice(next.length - MAX_TOASTS);
        }
        return next;
      });
      const timer = window.setTimeout(() => dismiss(id), kind === "error" ? durationMs * 2 : durationMs);
      timers.current.set(id, timer);
    },
    [dismiss, durationMs],
  );

  useEffect(() => {
    const activeTimers = timers.current;
    return () => {
      for (const timer of activeTimers.values()) window.clearTimeout(timer);
      activeTimers.clear();
    };
  }, []);

  return { toasts, push, dismiss };
}
