import { afterEach, describe, expect, it, vi } from "vitest";
import { ApiError, api, dailyHtmlUrl } from "../src/api/client";

function stubFetch(handler: (url: string, init?: RequestInit) => Response | Promise<Response>) {
  const fn = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => handler(String(input), init));
  vi.stubGlobal("fetch", fn);
  return fn;
}
const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status });

afterEach(() => vi.unstubAllGlobals());

describe("client API : requêtes", () => {
  it("envoie du JSON avec l'en-tête voulu, et rien pour un GET", async () => {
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

  it("démarrer une collecte : corps absent pour « toutes les sources », source_ids sinon", async () => {
    const fetchMock = stubFetch(() => json({ run_id: 1 }, 202));
    await api.startCollect();
    await api.startCollect([4, 5]);
    expect(fetchMock.mock.calls[0]![1]).toMatchObject({ body: undefined });
    expect(fetchMock.mock.calls[1]![1]).toMatchObject({ body: '{"source_ids":[4,5]}' });
  });

  it("une réponse 204 ne renvoie rien", async () => {
    stubFetch(() => new Response(null, { status: 204 }));
    await expect(api.deleteFolder(1)).resolves.toBeUndefined();
  });
});

describe("client API : erreurs", () => {
  it("réseau coupé : message clair, statut 0", async () => {
    stubFetch(() => { throw new TypeError("Failed to fetch"); });
    const error = await api.counts().catch((e) => e);
    expect(error).toBeInstanceOf(ApiError);
    expect(error).toMatchObject({ status: 0 });
    expect(error.message).toMatch(/Impossible de joindre DAILY/);
  });

  it("l'annulation d'une requête n'est pas une erreur réseau", async () => {
    stubFetch(() => { throw new DOMException("annulé", "AbortError"); });
    const error = await api.counts().catch((e) => e);
    expect(error).not.toBeInstanceOf(ApiError);
    expect(error.name).toBe("AbortError");
  });

  it.each([
    [404, { detail: "article introuvable" }, "article introuvable"],
    [422, { detail: [{ loc: ["body", "name"], msg: "String should have at least 1 character" }] }, "String should have at least 1 character"],
    [409, { detail: { message: "une collecte est déjà en cours", run_id: 3 } }, "une collecte est déjà en cours"],
    [500, { autre: "forme" }, "Erreur 500"],
  ])("HTTP %i -> message lisible", async (status, body, message) => {
    stubFetch(() => json(body, status));
    const error = await api.counts().catch((e) => e);
    expect(error).toMatchObject({ status, message });
  });

  it("garde le détail structuré (utile pour le 409 « source archivée »)", async () => {
    stubFetch(() => json({ detail: { message: "existe", existing_source_id: 9, archived: true } }, 409));
    const error = await api.createSource({ feed_url: "https://x.org/f", name: "X" }).catch((e) => e);
    expect(error.detail).toEqual({ message: "existe", existing_source_id: 9, archived: true });
  });

  it("corps d'erreur qui n'est pas du JSON (page d'erreur d'un proxy)", async () => {
    stubFetch(() => new Response("<html>Bad gateway</html>", { status: 502 }));
    const error = await api.counts().catch((e) => e);
    expect(error).toMatchObject({ status: 502 });
    expect(error.message).toContain("Bad gateway");
  });
});


describe("client API : IA et DISCOVER", () => {
  const evaluation = { relevant: true, daily: false, category_key: "economy", category_label: "Économie", daily_section: "world", ai: null, override: null, prefilter_status: "passed", prefilter_reason: null };

  it("décision manuelle : PUT avec corps JSON, retour à l'IA : DELETE qui renvoie la décision", async () => {
    const fetchMock = stubFetch(() => json(evaluation));
    await api.putOverride(5, { relevant: false, category_key: null });
    expect(fetchMock.mock.calls[0]![0]).toBe("/api/articles/5/override");
    expect(fetchMock.mock.calls[0]![1]).toMatchObject({ method: "PUT", body: '{"relevant":false,"category_key":null}' });

    expect(await api.deleteOverride(5)).toEqual(evaluation);                         // pas de 204 : la décision effective est renvoyée
    expect(fetchMock.mock.calls[1]![1]).toMatchObject({ method: "DELETE" });
    await api.reevaluate(5);
    expect(fetchMock.mock.calls[2]).toMatchObject([ "/api/articles/5/reevaluate", { method: "POST" } ]);
  });

  it("évaluation : limite facultative, annulation, état", async () => {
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

  it("actualiser avec évaluation : le corps n'est envoyé que si nécessaire", async () => {
    const fetchMock = stubFetch(() => json({ run_id: 1 }, 202));
    await api.startCollect();
    await api.startCollect(undefined, { evaluate: true });
    await api.startCollect([2], { evaluate: true });
    await api.startCollect([2], { evaluate: false });
    expect(fetchMock.mock.calls.map((call) => (call[1] as RequestInit).body)).toEqual([
      undefined, '{"evaluate":true}', '{"source_ids":[2],"evaluate":true}', '{"source_ids":[2]}',
    ]);
  });

  it("DISCOVER : liste, thèmes et historique", async () => {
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
      "/api/discover/categories?",
      "/api/discover/days?limit=7",
    ]);
  });

  it("DAILY : archives, détail, génération et URL HTML", async () => {
    const fetchMock = stubFetch((url) =>
      json(url === "/api/daily/generate" ? { created: false, issue: null, message: "Rien" } : []),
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

  it("réglages et filtre statut FEED", async () => {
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
});
