import { useCallback, useEffect, useState } from "react";
import { parseHash, toHash, type Route } from "../lib/route";

type Update = Route | ((current: Route) => Route);

/** Route courante, lue dans l'adresse (#/feed?...) ; ``navigate`` met l'adresse à jour. */
export function useHashRoute(): [Route, (next: Update, options?: { replace?: boolean }) => void] {
  const [route, setRoute] = useState<Route>(() => parseHash(window.location.hash));

  useEffect(() => {
    const onChange = () => setRoute(parseHash(window.location.hash));
    window.addEventListener("hashchange", onChange);
    return () => window.removeEventListener("hashchange", onChange);
  }, []);

  const navigate = useCallback((next: Update, options?: { replace?: boolean }) => {
    const target = typeof next === "function" ? next(parseHash(window.location.hash)) : next;
    const hash = toHash(target);
    if (hash === window.location.hash) return;
    if (options?.replace) window.history.replaceState(null, "", hash);  // pas d'entrée d'historique (saisie de recherche)
    else window.location.hash = hash;
    setRoute(parseHash(hash));
  }, []);

  return [route, navigate];
}
