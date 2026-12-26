import { useEffect, useRef } from "react";

/**
 * Single-key shortcuts (j, k, m, s, o, /). Ignored when typing in an input field
 * or when a modifier key (Ctrl, Cmd, Alt) is held, so they never interfere with typing or browser shortcuts.
 */
export function useShortcuts(handlers: Record<string, () => void>, enabled = true): void {
  const handlersRef = useRef(handlers);
  handlersRef.current = handlers;

  useEffect(() => {
    if (!enabled) return;
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.ctrlKey || event.metaKey || event.altKey || event.defaultPrevented) return;
      const target = event.target as HTMLElement | null;
      if (target && (["INPUT", "TEXTAREA", "SELECT"].includes(target.tagName) || target.isContentEditable)) return;
      const handler = handlersRef.current[event.key];
      if (handler) {
        event.preventDefault();
        handler();
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [enabled]);
}
