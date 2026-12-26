import type { SourceRef } from "../api/types";

/** Relative date in English: "just now", "5 min ago", "yesterday", "Nov 12". */
export function formatRelative(iso: string | null, now: Date = new Date()): string {
  if (!iso) return "unknown date";
  const moment = new Date(iso);
  if (Number.isNaN(moment.getTime())) return "unknown date";
  const seconds = Math.round((now.getTime() - moment.getTime()) / 1000);
  if (seconds < 60) return "just now";  // includes dates slightly in the future (clock skew)
  const minutes = Math.floor(seconds / 60);
  if (minutes < 60) return `${minutes} min ago`;
  const hours = Math.floor(minutes / 60);
  if (hours < 24) return `${hours} h ago`;
  const days = Math.floor(hours / 24);
  if (days === 1) return "yesterday";
  if (days < 7) return `${days} d ago`;
  const sameYear = moment.getFullYear() === now.getFullYear();
  return moment.toLocaleDateString("en-US", { day: "numeric", month: "short", ...(sameYear ? {} : { year: "numeric" }) });
}

export function formatFull(iso: string | null): string {
  if (!iso) return "unknown date";
  const moment = new Date(iso);
  if (Number.isNaN(moment.getTime())) return "unknown date";
  return moment.toLocaleString("en-US", { dateStyle: "long", timeStyle: "short" });
}

/** Only http(s) URLs are opened or displayed: feed content is untrusted data. */
export function isSafeUrl(url: string | null | undefined): url is string {
  if (!url) return false;
  try {
    const parsed = new URL(url);
    return parsed.protocol === "http:" || parsed.protocol === "https:";
  } catch {
    return false;
  }
}

/** "Guardian" or "BBC +1" when the article comes from multiple sources. */
export function sourceLabel(sources: SourceRef[]): string {
  if (sources.length === 0) return "unknown source";
  const [first, ...others] = sources;
  return others.length ? `${first!.name} +${others.length}` : first!.name;
}

export function plural(count: number, singular: string, pluralForm: string = `${singular}s`): string {
  return `${count} ${count === 1 ? singular : pluralForm}`;
}
