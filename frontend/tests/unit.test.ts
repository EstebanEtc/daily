import { describe, expect, it } from "vitest";
import { articlesPath, describeDetail, discoverParams } from "../src/api/client";
import type { RunOut } from "../src/api/types";
import { archivedSourceId } from "../src/components/SourcesPage";
import { summarizeRun } from "../src/hooks/useCollect";
import { formatRelative, isSafeUrl, plural, sourceLabel } from "../src/lib/format";
import { DEFAULT_ROUTE, discoverKey, feedKey, parseHash, toHash } from "../src/lib/route";

describe("route (hash #/...)", () => {
  it("empty hash opens FEED without filters", () => {
    expect(parseHash("")).toEqual({ ...DEFAULT_ROUTE, sourceId: undefined, folderId: undefined, period: undefined });
    expect(toHash(DEFAULT_ROUTE)).toBe("#/feed");
  });

  it("full round-trip with all filters", () => {
    const route = { page: "feed" as const, sourceId: 3, category: "quantum_physics", unread: true, favorites: true, period: "7d" as const, q: "black hole", duplicates: true };
    const hash = toHash({ ...route, folderId: undefined });
    expect(hash).toBe("#/feed?source=3&category=quantum_physics&unread=1&favorites=1&period=7d&q=black+hole&duplicates=1");
    expect(parseHash(hash)).toMatchObject(route);
  });

  it("DISCOVER keeps its filters in the hash", () => {
    const route = { ...DEFAULT_ROUTE, page: "discover" as const, category: "none", selectedOn: "2026-11-22", sourceId: 2, unread: true };
    const hash = toHash(route);
    expect(hash).toBe("#/discover?source=2&category=none&selected_on=2026-11-22&unread=1");
    expect(parseHash(hash)).toMatchObject(route);
    expect(parseHash("#/discover?selected_on=invalid").selectedOn).toBeUndefined();
    expect(discoverKey(route)).not.toBe(discoverKey({ ...route, selectedOn: undefined }));
  });

  it("DAILY keeps the selected issue in the hash", () => {
    expect(parseHash("#/daily")).toMatchObject({ page: "daily", issueId: undefined });
    expect(parseHash("#/daily?issue=7")).toMatchObject({ page: "daily", issueId: 7 });
    expect(toHash({ ...DEFAULT_ROUTE, page: "daily", issueId: 7 })).toBe("#/daily?issue=7");
    expect(toHash({ ...DEFAULT_ROUTE, page: "daily" })).toBe("#/daily");
    expect(parseHash("#/settings").page).toBe("settings");
    expect(toHash({ ...DEFAULT_ROUTE, page: "settings" })).toBe("#/settings");
    expect(parseHash("#/feed?status=daily")).toMatchObject({ page: "feed", status: "daily" });
    expect(toHash({ ...DEFAULT_ROUTE, status: "relevant" })).toBe("#/feed?status=relevant");
  });

  it("search with special characters survives round-trip", () => {
    const q = "a&b=c?d#e é\"'<>";
    expect(parseHash(toHash({ ...DEFAULT_ROUTE, q })).q).toBe(q);
  });

  it("source takes precedence over folder; invalid values are ignored", () => {
    expect(parseHash("#/feed?source=2&folder=5")).toMatchObject({ sourceId: 2, folderId: undefined });
    expect(parseHash("#/feed?folder=5")).toMatchObject({ folderId: 5 });
    expect(parseHash("#/feed?source=abc&period=1y&unread=yes")).toMatchObject({ sourceId: undefined, period: undefined, unread: false });
    expect(parseHash("#/feed?source=0")).toMatchObject({ sourceId: undefined });
    expect(parseHash("#/feed?source=-3")).toMatchObject({ sourceId: undefined });
  });

  it("known pages, unknown page falls back to FEED, other pages have no filters", () => {
    expect(parseHash("#/sources").page).toBe("sources");
    expect(parseHash("#/discover").page).toBe("discover");
    expect(parseHash("#/anything-else").page).toBe("feed");
    expect(toHash({ ...DEFAULT_ROUTE, page: "sources", unread: true })).toBe("#/sources");
  });

  it("feedKey only changes when the list query changes", () => {
    expect(feedKey({ ...DEFAULT_ROUTE })).toBe(feedKey({ ...DEFAULT_ROUTE, page: "sources" }));
    expect(feedKey({ ...DEFAULT_ROUTE, q: "  x " })).toBe(feedKey({ ...DEFAULT_ROUTE, q: "x" }));
    expect(feedKey({ ...DEFAULT_ROUTE, unread: true })).not.toBe(feedKey(DEFAULT_ROUTE));
  });
});

describe("format", () => {
  const now = new Date("2026-11-22T12:00:00Z");
  it("relative dates", () => {
    expect(formatRelative("2026-11-22T11:59:40Z", now)).toBe("just now");
    expect(formatRelative("2026-11-22T12:05:00Z", now)).toBe("just now");          // slightly in the future
    expect(formatRelative("2026-11-22T11:55:00Z", now)).toBe("5 min ago");
    expect(formatRelative("2026-11-22T09:00:00Z", now)).toBe("3 h ago");
    expect(formatRelative("2026-11-21T09:00:00Z", now)).toBe("yesterday");
    expect(formatRelative("2026-11-18T12:00:00Z", now)).toBe("4 d ago");
    expect(formatRelative("2026-10-12T12:00:00Z", now)).toMatch(/Oct 12/);
    expect(formatRelative("2025-03-02T12:00:00Z", now)).toMatch(/2025/);
    expect(formatRelative(null, now)).toBe("unknown date");
    expect(formatRelative("not a date", now)).toBe("unknown date");
  });

  it("only http(s) URLs are safe", () => {
    expect(isSafeUrl("https://example.org/a?b=1")).toBe(true);
    expect(isSafeUrl("http://example.org")).toBe(true);
    for (const bad of ["javascript:alert(1)", "data:text/html,<b>x</b>", "file:///etc/passwd", "//example.org", "example.org", "", null, undefined]) {
      expect(isSafeUrl(bad as string)).toBe(false);
    }
  });

  it("labels", () => {
    expect(sourceLabel([])).toBe("unknown source");
    expect(sourceLabel([{ id: 1, name: "BBC" }])).toBe("BBC");
    expect(sourceLabel([{ id: 1, name: "BBC" }, { id: 2, name: "Guardian" }, { id: 3, name: "Le Monde" }])).toBe("BBC +2");
    expect(plural(1, "article")).toBe("1 article");
    expect(plural(2, "article")).toBe("2 articles");
    expect(plural(0, "new article", "new articles")).toBe("0 new articles");
    expect(plural(3, "new article", "new articles")).toBe("3 new articles");
  });
});

describe("API client", () => {
  it("builds list query string", () => {
    expect(articlesPath({})).toBe("/api/articles?limit=50");
    expect(articlesPath({ sourceId: 3, unread: true, favorites: true, period: "24h", q: " étoile ", includeDuplicates: true, limit: 20, cursor: "abc" }))
      .toBe("/api/articles?source_id=3&unread=true&favorites=true&period=24h&q=%C3%A9toile&include_duplicates=true&limit=20&cursor=abc");
    expect(articlesPath({ folderId: 2, unread: false, q: "   " })).toBe("/api/articles?folder_id=2&limit=50");
  });

  it("builds DISCOVER queries and category filter", () => {
    expect(articlesPath({ category: "quantum_physics", unread: true })).toBe("/api/articles?unread=true&category=quantum_physics&limit=50");
    expect(discoverParams({}).toString()).toBe("limit=50");
    expect(discoverParams({ category: "none", sourceId: 2, period: "7d", selectedOn: "2026-11-22", q: " étoile ", unread: true, favorites: true, limit: 20, cursor: "c" }).toString())
      .toBe("source_id=2&period=7d&unread=true&favorites=true&category=none&selected_on=2026-11-22&q=%C3%A9toile&limit=20&cursor=c");
    expect(discoverParams({ q: "   ", unread: false }).toString()).toBe("limit=50");
  });

  it("formats FastAPI error details cleanly", () => {
    expect(describeDetail("article not found", "x")).toBe("article not found");
    expect(describeDetail([{ msg: "Value error, specify is_read" }, { msg: "field required" }], "x")).toBe("specify is_read; field required");
    expect(describeDetail({ message: "a collection is already running", run_id: 4 }, "x")).toBe("a collection is already running");
    expect(describeDetail({}, "fallback")).toBe("fallback");
    expect(describeDetail(null, "fallback")).toBe("fallback");
  });

  it("detects an archived source in a 409 error", () => {
    expect(archivedSourceId({ message: "m", existing_source_id: 7, archived: true })).toBe(7);
    expect(archivedSourceId({ message: "m", existing_source_id: 7, archived: false })).toBeNull();
    expect(archivedSourceId("text")).toBeNull();
    expect(archivedSourceId(null)).toBeNull();
  });

  it("summarizes a run", () => {
    const run = { status: "succeeded", articles_new: 3, feeds_failed: 0, articles_evaluated: 0, articles_relevant: 0, note: null, error: null } as RunOut;
    expect(summarizeRun(run)).toBe("3 new articles");
    expect(summarizeRun({ ...run, articles_new: 0 })).toBe("Nothing new");
    expect(summarizeRun({ ...run, articles_new: 1, feeds_failed: 2 })).toBe("1 new article · 2 failed sources");
    expect(summarizeRun({ ...run, status: "failed", error: "interrupted" })).toBe("Collection failed: interrupted.");
    expect(summarizeRun({ ...run, articles_evaluated: 4, articles_relevant: 2 })).toBe("3 new articles · 4 evaluated (2 relevant)");
    expect(summarizeRun({ ...run, feeds_total: 0, articles_evaluated: 5, articles_relevant: 1 })).toBe("5 articles evaluated (1 relevant)");
    expect(summarizeRun({ ...run, status: "cancelled" })).toBe("Run cancelled.");
  });
});
