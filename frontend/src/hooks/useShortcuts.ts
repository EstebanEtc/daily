import { useEffect, useRef } from "react";

/**
 * Raccourcis clavier à une touche (j, k, m, s, o, /). Ignorés quand on tape dans un champ de saisie
 * ou qu'une touche de modification (Ctrl, Cmd, Alt) est enfoncée : ils ne gênent ni la saisie ni les raccourcis du navigateur.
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
