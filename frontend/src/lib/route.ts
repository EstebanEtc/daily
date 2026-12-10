import type { FeedStatus, Period } from "../api/types";

/** Routage minimal par adresse (#/feed?source=3&unread=1...) : le bouton « retour » et le rechargement fonctionnent. */
export type Page = "feed" | "sources" | "discover" | "daily" | "settings";

export interface Route {
  page: Page;
  sourceId?: number;
  folderId?: number;
  category?: string;
  status?: FeedStatus;
  selectedOn?: string;
  issueId?: number;
  unread: boolean;
  favorites: boolean;
  period?: Period;
  q: string;
  duplicates: boolean;
}

export const DEFAULT_ROUTE: Route = { page: "feed", unread: false, favorites: false, q: "", duplicates: false };

const PAGES: readonly Page[] = ["feed", "sources", "discover", "daily", "settings"];
const PERIODS: readonly Period[] = ["24h", "7d", "30d"];
const STATUSES: readonly FeedStatus[] = ["relevant", "daily"];
const DAY_RE = /^\d{4}-\d{2}-\d{2}$/;

function positiveInt(value: string | null): number | undefined {
  if (value === null || !/^\d+$/.test(value)) return undefined;
  const number = Number(value);
  return number > 0 ? number : undefined;
}

export function parseHash(hash: string): Route {
  const raw = hash.replace(/^#\/?/, "");
  const separator = raw.indexOf("?");
  const path = separator === -1 ? raw : raw.slice(0, separator);
  const params = new URLSearchParams(separator === -1 ? "" : raw.slice(separator + 1));

  const page = PAGES.find((candidate) => candidate === path) ?? "feed";
  const sourceId = positiveInt(params.get("source"));
  const folderId = sourceId === undefined ? positiveInt(params.get("folder")) : undefined;  // la source prime sur le dossier
  const period = PERIODS.find((candidate) => candidate === params.get("period"));
  const status = page === "feed" ? STATUSES.find((candidate) => candidate === params.get("status")) : undefined;
  const category = params.get("category")?.trim() || undefined;
  const rawDay = params.get("selected_on");
  const selectedOn = rawDay && DAY_RE.test(rawDay) ? rawDay : undefined;
  const issueId = page === "daily" ? positiveInt(params.get("issue")) : undefined;

  return {
    page,
    sourceId,
    folderId,
    category,
    status,
    selectedOn,
    issueId,
    unread: params.get("unread") === "1",
    favorites: params.get("favorites") === "1",
    period,
    q: params.get("q") ?? "",
    duplicates: params.get("duplicates") === "1",
  };
}

export function toHash(route: Route): string {
  if (route.page === "daily") {
    return route.issueId ? `#/daily?issue=${route.issueId}` : "#/daily";
  }
  if (route.page !== "feed" && route.page !== "discover") return `#/${route.page}`;
  const params = new URLSearchParams();
  if (route.sourceId !== undefined) params.set("source", String(route.sourceId));
  else if (route.page === "feed" && route.folderId !== undefined) params.set("folder", String(route.folderId));
  if (route.category) params.set("category", route.category);
  if (route.page === "feed" && route.status) params.set("status", route.status);
  if (route.page === "discover" && route.selectedOn) params.set("selected_on", route.selectedOn);
  if (route.unread) params.set("unread", "1");
  if (route.favorites) params.set("favorites", "1");
  if (route.period) params.set("period", route.period);
  if (route.q.trim()) params.set("q", route.q.trim());
  if (route.page === "feed" && route.duplicates) params.set("duplicates", "1");
  const query = params.toString();
  return query ? `#/${route.page}?${query}` : `#/${route.page}`;
}

/** Clé identifiant le contenu de la liste FEED : change quand la liste doit être rechargée depuis le début. */
export function feedKey(route: Route): string {
  return JSON.stringify([
    route.sourceId, route.folderId, route.category, route.status, route.unread, route.favorites, route.period, route.q.trim(), route.duplicates,
  ]);
}

/** Clé identifiant le contenu de la liste DISCOVER. */
export function discoverKey(route: Route): string {
  return JSON.stringify([
    route.category, route.selectedOn, route.sourceId, route.unread, route.favorites, route.period, route.q.trim(),
  ]);
}
