import { afterEach, describe, expect, it, vi } from "vitest";
import { ApiError, api, dailyHtmlUrl, opmlExportUrl } from "../src/api/client";

function stubFetch(handler: (url: string, init?: RequestInit) => Response | Promise<Response>) {
  const fn = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => handler(String(input), init));
  vi.stubGlobal("fetch", fn);
  return fn;
}
const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status });

afterEach(() => vi.unstubAllGlobals());

describe("API client: requests", () => {
  it("sends JSON with the expected header, and nothing for a GET", async () => {
    const fetchMock = stubFetch(() => json({ is_read: true, is_favorite: false }));
    await api.patchState(5, { is_read: true });
    const [url, init] = fetchMock.mock.calls[0]!;
    expect(url).toBe("/api/articles/5/state");
    expect(init).toMatchObject({ method: "PATCH", body: '{"is_read":true}', headers: { "Content-Type": "application/json" } });

    stubFetch(() => json({ items: [], next_cursor: null }));
    await api.articles({ unread: true });
    const get = (globalThis.fetch as ReturnType<typeof vi.fn>).mock.calls[0]!;
    expect(get[1]).toMatchObject({ method: "GET", body: undefined, headers: undefined });
  });

  it("starting a collection: no body for all sources, source_ids otherwise", async () => {
    const fetchMock = stubFetch(() => json({ run_id: 1 }, 202));
    await api.startCollect();
    await api.startCollect([4, 5]);
    expect(fetchMock.mock.calls[0]![1]).toMatchObject({ body: undefined });
    expect(fetchMock.mock.calls[1]![1]).toMatchObject({ body: '{"source_ids":[4,5]}' });
  });

  it("a 204 response returns nothing", async () => {
    stubFetch(() => new Response(null, { status: 204 }));
    await expect(api.deleteFolder(1)).resolves.toBeUndefined();
  });
});

describe("API client: errors", () => {
  it("network offline: clear message, status 0", async () => {
    stubFetch(() => { throw new TypeError("Failed to fetch"); });
    const error = await api.counts().catch((e) => e);
    expect(error).toBeInstanceOf(ApiError);
    expect(error).toMatchObject({ status: 0 });
    expect(error.message).toMatch(/Unable to reach DAILY/);
  });

  it("request cancellation is not a network error", async () => {
    stubFetch(() => { throw new DOMException("aborted", "AbortError"); });
    const error = await api.counts().catch((e) => e);
    expect(error).not.toBeInstanceOf(ApiError);
    expect(error.name).toBe("AbortError");
  });

  it.each([
    [404, { detail: "article not found" }, "article not found"],
    [422, { detail: [{ loc: ["body", "name"], msg: "String should have at least 1 character" }] }, "String should have at least 1 character"],
    [409, { detail: { message: "a collection is already running", run_id: 3 } }, "a collection is already running"],
    [500, { other: "shape" }, "Error 500"],
  ])("HTTP %i -> readable message", async (status, body, message) => {
    stubFetch(() => json(body, status));
    const error = await api.counts().catch((e) => e);
    expect(error).toMatchObject({ status, message });
  });

  it("keeps structured detail (used for 409 archived source)", async () => {
    stubFetch(() => json({ detail: { message: "already exists", existing_source_id: 9, archived: true } }, 409));
    const error = await api.createSource({ feed_url: "https://x.org/f", name: "X" }).catch((e) => e);
    expect(error.detail).toEqual({ message: "already exists", existing_source_id: 9, archived: true });
  });

  it("non-JSON error body (proxy error page)", async () => {
    stubFetch(() => new Response("<html>Bad gateway</html>", { status: 502 }));
    const error = await api.counts().catch((e) => e);
    expect(error).toMatchObject({ status: 502 });
    expect(error.message).toContain("Bad gateway");
  });
});

describe("API client: AI and DISCOVER", () => {
  const evaluation = { relevant: true, daily: false, category_key: "economy", category_label: "Economy", daily_section: "world", ai: null, override: null, prefilter_status: "passed", prefilter_reason: null };

  it("manual override: PUT with JSON body, revert to AI: DELETE returning the decision", async () => {
    const fetchMock = stubFetch(() => json(evaluation));
    await api.putOverride(5, { relevant: false, category_key: null });
    expect(fetchMock.mock.calls[0]![0]).toBe("/api/articles/5/override");
    expect(fetchMock.mock.calls[0]![1]).toMatchObject({ method: "PUT", body: '{"relevant":false,"category_key":null}' });

    expect(await api.deleteOverride(5)).toEqual(evaluation);                         // not 204: the effective decision is returned
    expect(fetchMock.mock.calls[1]![1]).toMatchObject({ method: "DELETE" });
    await api.reevaluate(5);
    expect(fetchMock.mock.calls[2]).toMatchObject(["/api/articles/5/reevaluate", { method: "POST" }]);
  });

  it("evaluation: optional limit, cancellation, status", async () => {
    const fetchMock = stubFetch(() => json({ run_id: 3 }, 202));
    await api.startEvaluate();
    await api.startEvaluate(40);
    await api.cancelRun(3);
    await api.aiStatus();
    expect(fetchMock.mock.calls.map((call) => [call[0], (call[1] as RequestInit).method, (call[1] as RequestInit).body])).toEqual([
      ["/api/runs/evaluate", "POST", undefined],
      ["/api/runs/evaluate", "POST", '{"limit":40}'],
      ["/api/runs/3/cancel", "POST", undefined],
      ["/api/ai/status", "GET", undefined],
    ]);
  });

  it("refresh with evaluation: body is only sent when needed", async () => {
    const fetchMock = stubFetch(() => json({ run_id: 1 }, 202));
    await api.startCollect();
    await api.startCollect(undefined, { evaluate: true });
    await api.startCollect([2], { evaluate: true });
    await api.startCollect([2], { evaluate: false });
    expect(fetchMock.mock.calls.map((call) => (call[1] as RequestInit).body)).toEqual([
      undefined, '{"evaluate":true}', '{"source_ids":[2],"evaluate":true}', '{"source_ids":[2]}',
    ]);
  });

  it("DISCOVER: list, topics, and history", async () => {
    const fetchMock = stubFetch((url) => json(url.startsWith("/api/discover?") ? { items: [], next_cursor: null } : []));
    await api.discover({ category: "mathematics", period: "7d", limit: 10 });
    await api.categories();
    await api.discoverCategories({ period: "24h", unread: true });
    await api.discoverCategories();
    await api.discoverDays(7);
    expect(fetchMock.mock.calls.map((call) => call[0])).toEqual([
      "/api/discover?period=7d&category=mathematics&limit=10",
      "/api/categories",
      "/api/discover/categories?period=24h&unread=true",
      "/api/discover/categories",
      "/api/discover/days?limit=7",
    ]);
  });

  it("DAILY: archives, detail, generation, and HTML URL", async () => {
    const fetchMock = stubFetch((url) =>
      json(url === "/api/daily/generate" ? { created: false, issue: null, message: "Nothing" } : []),
    );
    await api.dailyIssues(10);
    await api.dailyIssue(4);
    await api.generateDaily();
    await api.exportDaily(4);
    expect(fetchMock.mock.calls.map((call) => [call[0], (call[1] as RequestInit).method])).toEqual([
      ["/api/daily/issues?limit=10", "GET"],
      ["/api/daily/issues/4", "GET"],
      ["/api/daily/generate", "POST"],
      ["/api/daily/issues/4/export", "POST"],
    ]);
    expect(dailyHtmlUrl(4)).toBe("/api/daily/issues/4/html");
  });

  it("settings and FEED status filter", async () => {
    const fetchMock = stubFetch(() => json({}));
    await api.settings();
    await api.saveSettings({ relevance_min_for_discover: 8 });
    await api.articles({ status: "daily" });
    expect(fetchMock.mock.calls.map((call) => [call[0], (call[1] as RequestInit).method])).toEqual([
      ["/api/settings", "GET"],
      ["/api/settings", "PUT"],
      ["/api/articles?status=daily&limit=50", "GET"],
    ]);
  });

  it("latestRun, OPML import, and OPML export URL", async () => {
    const fetchMock = stubFetch((url) =>
      json(url === "/api/sources/opml" ? { added: 1, skipped: 0, invalid: 0, folders_created: 0 } : { id: 9, status: "running" }),
    );
    await api.latestRun();
    await api.importOpml("<opml version=\"2.0\"/>");
    expect(fetchMock.mock.calls.map((call) => [call[0], (call[1] as RequestInit).method, (call[1] as RequestInit).body])).toEqual([
      ["/api/runs/latest", "GET", undefined],
      ["/api/sources/opml", "POST", '{"xml":"<opml version=\\"2.0\\"/>"}'],
    ]);
    expect(opmlExportUrl()).toBe("/api/sources/opml");
  });
});
