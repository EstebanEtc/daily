import type { SourceRef } from "../api/types";

/** Date relative en français : « à l'instant », « il y a 5 min », « hier », « 12 nov. ». */
export function formatRelative(iso: string | null, now: Date = new Date()): string {
  if (!iso) return "date inconnue";
  const moment = new Date(iso);
  if (Number.isNaN(moment.getTime())) return "date inconnue";
  const seconds = Math.round((now.getTime() - moment.getTime()) / 1000);
  if (seconds < 60) return "à l'instant";  // inclut les dates légèrement dans le futur (décalage d'horloge)
  const minutes = Math.floor(seconds / 60);
  if (minutes < 60) return `il y a ${minutes} min`;
  const hours = Math.floor(minutes / 60);
  if (hours < 24) return `il y a ${hours} h`;
  const days = Math.floor(hours / 24);
  if (days === 1) return "hier";
  if (days < 7) return `il y a ${days} j`;
  const sameYear = moment.getFullYear() === now.getFullYear();
  return moment.toLocaleDateString("fr-FR", { day: "numeric", month: "short", ...(sameYear ? {} : { year: "numeric" }) });
}

export function formatFull(iso: string | null): string {
  if (!iso) return "date inconnue";
  const moment = new Date(iso);
  if (Number.isNaN(moment.getTime())) return "date inconnue";
  return moment.toLocaleString("fr-FR", { dateStyle: "long", timeStyle: "short" });
}

/** Seules les adresses http(s) sont ouvertes ou affichées : le contenu des flux est une donnée non fiable. */
export function isSafeUrl(url: string | null | undefined): url is string {
  if (!url) return false;
  try {
    const parsed = new URL(url);
    return parsed.protocol === "http:" || parsed.protocol === "https:";
  } catch {
    return false;
  }
}

/** « Guardian » ou « BBC +1 » quand l'article vient de plusieurs sources. */
export function sourceLabel(sources: SourceRef[]): string {
  if (sources.length === 0) return "source inconnue";
  const [first, ...others] = sources;
  return others.length ? `${first!.name} +${others.length}` : first!.name;
}

export function plural(count: number, singular: string, pluralForm: string = `${singular}s`): string {
  return `${count} ${count > 1 ? pluralForm : singular}`;
}
