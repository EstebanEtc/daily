import { vi } from "vitest";
import type {
  AiStatus, ArticleEvaluation, ArticleOut, CategoryOut, DailyIssueDetail, DailyIssueSummary, DuplicateOut,
  FolderOut, OpmlImportResult, OverrideOut, PreviewOut, RunOut, SettingsOut, SourceOut,
} from "../src/api/types";

export interface Call {
  method: string;
  path: string;
  query: URLSearchParams;
  body: any;
}

export const DEFAULT_CATEGORIES: CategoryOut[] = [
  { key: "geopolitics_diplomacy", label: "Geopolitics & diplomacy", daily_section: "world" },
  { key: "quantum_physics", label: "Quantum physics", daily_section: "physics_mathematics" },
  { key: "archaeology_history", label: "Archaeology & history", daily_section: "something_different" },
  { key: "other", label: "Other (off-topic)", daily_section: null },
];

export function defaultEvaluation(): ArticleEvaluation {
  return {
    relevant: false, daily: false, category_key: null, category_label: null, daily_section: null,
    ai: null, override: null, prefilter_status: "pending", prefilter_reason: null,
  };
}

export function makeSource(id: number, overrides: Partial<SourceOut> = {}): SourceOut {
  return {
    id, name: `Source ${id}`, feed_url: `https://s${id}.org/feed`, site_url: null, folder_id: null, language: "en",
    is_active: true, archived_at: null, last_fetched_at: new Date(Date.now() - 3600_000).toISOString(),
    last_status: "ok", consecutive_failures: 0, article_count: 0, unread_count: 0, ...overrides,
  };
}

export function makeFolder(id: number, name: string, overrides: Partial<FolderOut> = {}): FolderOut {
  return { id, name, position: id, source_count: 0, unread_count: 0, ...overrides };
}

export function makeArticle(id: number, sourceId = 1, overrides: Partial<ArticleOut> = {}): ArticleOut {
  const when = new Date(Date.now() - id * 3600_000).toISOString();
  return {
    id, title: `Article ${id}`, description: `Description of article ${id}`, url: `https://example.org/${id}`,
    published_at: when, first_seen_at: when, image_url: null, author: null, language: "en",
    sources: [{ id: sourceId, name: `Source ${sourceId}` }], is_read: false, is_favorite: false,
    cluster_id: null, duplicates_count: 0, ...overrides,
  };
}

const fold = (text: string) => text.normalize("NFD").replace(/\p{M}/gu, "").toLowerCase();

function json(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
}

/** Fake server: same routes and response shapes as the real API (contract verified separately). */
export class FakeApi {
  articles: ArticleOut[] = [];
  folders: FolderOut[] = [];
  sources: SourceOut[] = [];
  categories: CategoryOut[] = [...DEFAULT_CATEGORIES];
  evaluations: Record<number, ArticleEvaluation> = {};
  dailyIssueList: DailyIssueDetail[] = [];
  settingsData: SettingsOut = {
    profile: "# Editorial profile\nPhysics and geopolitics.",
    relevance_min_for_discover: 7,
    importance_min_for_daily: 7,
    max_world: 10,
    max_physics_mathematics: 5,
    max_scientific_breakthroughs: 3,
    max_something_different: 1,
    icloud_dir: "",
    ollama_model: "gemma4:e4b",
    available_models: ["gemma4:e4b", "qwen3:8b"],
  };
  opmlImportResult: OpmlImportResult = { added: 2, skipped: 1, invalid: 0, folders_created: 1 };
  latestRun: RunOut | null = null;
  aiStatusData: AiStatus = {
    ollama: { reachable: true, model: "gemma4:e4b", model_installed: true, error: null },
    profile_version: 1,
    prompt_version: "evaluate_v0:abc",
    freshness_days: 7,
    pending: 0,
    up_to_date: 0,
    given_up: 0,
    rejected: 0,
    relevance_threshold: 7,
    importance_threshold: 7,
  };
  hidden = new Set<number>();                                   // duplicates hidden by default
  duplicates: Record<number, DuplicateOut[]> = {};
  previews: Record<string, PreviewOut | { status: number; detail: unknown }> = {};
  createConflict: { status: number; detail: unknown } | null = null;
  collect = {
    polls: 2,
    conflictRunId: null as number | null,
    newArticles: 0,
    evaluated: 0,
    relevant: 0,
    note: null as string | null,
    onFinish: (() => {}) as () => void,
  };
  failures: { method: string; pattern: RegExp; status: number; detail: unknown; once: boolean }[] = [];
  unreachable = false;
  calls: Call[] = [];
  private runs = new Map<number, { polled: number; evalOnly: boolean; cancelled: boolean }>();
  private nextRunId = 1;

  install(): this {
    vi.stubGlobal("fetch", this.fetch);
    return this;
  }

  failOn(method: string, pattern: RegExp, status = 500, detail: unknown = "Simulated error", once = true): void {
    this.failures.push({ method, pattern, status, detail, once });
  }

  callsTo(method: string, pattern: RegExp): Call[] {
    return this.calls.filter((call) => call.method === method && pattern.test(call.path));
  }

  fetch = async (input: RequestInfo | URL, init?: RequestInit): Promise<Response> => {
    if (this.unreachable) throw new TypeError("Failed to fetch");
    const url = new URL(String(input), "http://localhost");
    const method = (init?.method ?? "GET").toUpperCase();
    const body = init?.body ? JSON.parse(String(init.body)) : undefined;
    this.calls.push({ method, path: url.pathname, query: url.searchParams, body });

    const failure = this.failures.find((f) => f.method === method && f.pattern.test(url.pathname));
    if (failure) {
      if (failure.once) this.failures.splice(this.failures.indexOf(failure), 1);
      return json({ detail: failure.detail }, failure.status);
    }
    return this.route(method, url, body);
  };

  // ------------------------------------------------------------------ routes

  private route(method: string, url: URL, body: any): Response {
    const path = url.pathname;
    const params = url.searchParams;
    let match: RegExpMatchArray | null;

    if (method === "GET" && path === "/api/articles") return this.listArticles(params);
    if (method === "POST" && path === "/api/articles/mark-read") return this.markRead(body);
    if (method === "GET" && (match = path.match(/^\/api\/articles\/(\d+)$/))) {
      const article = this.find(Number(match[1]));
      return article
        ? json({ ...article, duplicates: this.duplicates[article.id] ?? [], evaluation: this.evaluationOf(article.id) })
        : json({ detail: "article not found" }, 404);
    }
    if (method === "PATCH" && (match = path.match(/^\/api\/articles\/(\d+)\/state$/))) {
      const article = this.find(Number(match[1]));
      if (!article) return json({ detail: "article not found" }, 404);
      if (body.is_read !== undefined && body.is_read !== null) article.is_read = body.is_read;
      if (body.is_favorite !== undefined && body.is_favorite !== null) article.is_favorite = body.is_favorite;
      return json({ is_read: article.is_read, is_favorite: article.is_favorite });
    }
    if (method === "PUT" && (match = path.match(/^\/api\/articles\/(\d+)\/override$/))) {
      return this.putOverride(Number(match[1]), body);
    }
    if (method === "DELETE" && (match = path.match(/^\/api\/articles\/(\d+)\/override$/))) {
      return this.deleteOverride(Number(match[1]));
    }
    if (method === "POST" && (match = path.match(/^\/api\/articles\/(\d+)\/reevaluate$/))) {
      return this.reevaluate(Number(match[1]));
    }
    if (method === "GET" && path === "/api/counts") return json(this.counts());
    if (method === "GET" && path === "/api/categories") return json(this.categories);

    if (method === "GET" && path === "/api/discover") return this.listDiscover(params);
    if (method === "GET" && path === "/api/discover/categories") return json(this.discoverCategories(params));
    if (method === "GET" && path === "/api/discover/days") return json(this.discoverDays());

    if (method === "GET" && path === "/api/daily/issues") return json(this.listDailyIssues());
    if (method === "GET" && (match = path.match(/^\/api\/daily\/issues\/(\d+)$/))) {
      const issue = this.dailyIssueList.find((item) => item.id === Number(match![1]));
      return issue ? json(this.hydrateDaily(issue)) : json({ detail: "DAILY issue not found" }, 404);
    }
    if (method === "POST" && path === "/api/daily/generate") return this.generateDaily();
    if (method === "POST" && (match = path.match(/^\/api\/daily\/issues\/(\d+)\/export$/))) {
      const issue = this.dailyIssueList.find((item) => item.id === Number(match![1]));
      if (!issue) return json({ detail: "DAILY issue not found" }, 404);
      const filename = `${issue.issue_date}.html`;
      issue.exported_path = filename;
      return json({
        configured: true,
        exported: true,
        exported_path: filename,
        message: `Exported to iCloud (${filename}).`,
      });
    }

    if (method === "GET" && path === "/api/ai/status") return json(this.aiStatusData);

    if (method === "GET" && path === "/api/settings") return json(this.settingsData);
    if (method === "PUT" && path === "/api/settings") {
      this.settingsData = { ...this.settingsData, ...body };
      return json(this.settingsData);
    }

    if (method === "GET" && path === "/api/folders") return json(this.folders.map((f) => this.folderOut(f)));
    if (method === "POST" && path === "/api/folders") {
      if (this.folders.some((f) => f.name === body.name)) return json({ detail: `a folder "${body.name}" already exists` }, 409);
      const folder = makeFolder(Math.max(0, ...this.folders.map((f) => f.id)) + 1, body.name);
      this.folders.push(folder);
      return json(folder, 201);
    }
    if ((match = path.match(/^\/api\/folders\/(\d+)$/))) {
      const folder = this.folders.find((f) => f.id === Number(match![1]));
      if (!folder) return json({ detail: "folder not found" }, 404);
      if (method === "PATCH") {
        if (body.name) folder.name = body.name;
        return json(this.folderOut(folder));
      }
      if (method === "DELETE") {
        this.folders = this.folders.filter((f) => f !== folder);
        this.sources.forEach((s) => s.folder_id === folder.id && (s.folder_id = null));
        return new Response(null, { status: 204 });
      }
    }

    if (method === "GET" && path === "/api/sources") {
      const withArchived = params.get("include_archived") === "true";
      return json(this.sources.filter((s) => withArchived || !s.archived_at).map((s) => this.sourceOut(s)));
    }
    if (method === "POST" && path === "/api/sources/opml") {
      return json(this.opmlImportResult);
    }
    if (method === "POST" && path === "/api/sources/preview") {
      const preview = this.previews[body.url];
      if (!preview) return json({ detail: "unreachable address: HTTP 404" }, 502);
      return "status" in preview ? json({ detail: preview.detail }, preview.status) : json(preview);
    }
    if (method === "POST" && path === "/api/sources") {
      if (this.createConflict) return json({ detail: this.createConflict.detail }, this.createConflict.status);
      const source = makeSource(Math.max(0, ...this.sources.map((s) => s.id)) + 1, {
        name: body.name, feed_url: body.feed_url, language: body.language ?? null, folder_id: body.folder_id ?? null,
        last_fetched_at: null, last_status: null,
      });
      this.sources.push(source);
      return json(this.sourceOut(source), 201);
    }
    if ((match = path.match(/^\/api\/sources\/(\d+)$/))) {
      const source = this.sources.find((s) => s.id === Number(match![1]));
      if (!source) return json({ detail: "source not found" }, 404);
      if (method === "PATCH") {
        if (body.name != null) source.name = body.name;
        if ("language" in body) source.language = body.language;
        if ("folder_id" in body) source.folder_id = body.folder_id;
        if (body.is_active != null) source.is_active = body.is_active;
        if (body.archived != null) source.archived_at = body.archived ? new Date().toISOString() : null;
        return json(this.sourceOut(source));
      }
      if (method === "DELETE") {
        source.archived_at = source.archived_at ?? new Date().toISOString();
        return new Response(null, { status: 204 });
      }
    }

    if (method === "POST" && path === "/api/runs/collect") {
      if (this.collect.conflictRunId !== null) {
        this.runs.set(this.collect.conflictRunId, { polled: 0, evalOnly: false, cancelled: false });
        return json({ detail: { message: "a collection is already running", run_id: this.collect.conflictRunId } }, 409);
      }
      const id = this.nextRunId++;
      this.runs.set(id, { polled: 0, evalOnly: false, cancelled: false });
      return json({ run_id: id }, 202);
    }
    if (method === "POST" && path === "/api/runs/evaluate") {
      const id = this.nextRunId++;
      this.runs.set(id, { polled: 0, evalOnly: true, cancelled: false });
      return json({ run_id: id }, 202);
    }
    if (method === "POST" && (match = path.match(/^\/api\/runs\/(\d+)\/cancel$/))) {
      const run = this.runs.get(Number(match[1]));
      if (!run) return json({ detail: "run not found" }, 404);
      run.cancelled = true;
      return json({ run_id: Number(match[1]) }, 202);
    }
    if (method === "GET" && path === "/api/runs/latest") {
      if (!this.latestRun) return json({ detail: "no runs found" }, 404);
      if (!this.runs.has(this.latestRun.id)) {
        this.runs.set(this.latestRun.id, {
          polled: 0,
          evalOnly: this.latestRun.feeds_total === 0,
          cancelled: this.latestRun.status === "cancelled",
        });
      }
      return json(this.latestRun);
    }
    if (method === "GET" && (match = path.match(/^\/api\/runs\/(\d+)$/))) return this.runOut(Number(match[1]));
    if (method === "GET" && path === "/api/health") return json({ status: "ok", schema_version: 3, collecting: false });

    return json({ detail: `unmocked route: ${method} ${path}` }, 404);
  }

  // ------------------------------------------------------------------ data

  private find(id: number): ArticleOut | undefined {
    return this.articles.find((a) => a.id === id);
  }

  private evaluationOf(id: number): ArticleEvaluation {
    return this.evaluations[id] ?? defaultEvaluation();
  }

  private recomputeEffective(ev: ArticleEvaluation): ArticleEvaluation {
    const ov = ev.override;
    const ai = ev.ai;
    const relevant = ov?.relevant !== undefined && ov.relevant !== null ? ov.relevant : (ai?.relevant ?? false);
    const daily = relevant
      ? (ov?.daily !== undefined && ov.daily !== null ? ov.daily : (ai?.daily ?? false))
      : false;
    const categoryKey = ov?.category_key !== undefined && ov.category_key !== null
      ? ov.category_key
      : (ai?.category_key ?? null);
    const category = this.categories.find((c) => c.key === categoryKey) ?? null;
    return {
      ...ev,
      relevant,
      daily,
      category_key: categoryKey,
      category_label: category?.label ?? null,
      daily_section: category?.daily_section ?? null,
    };
  }

  private putOverride(id: number, body: any): Response {
    if (!this.find(id)) return json({ detail: "article not found" }, 404);
    const current = this.evaluationOf(id);
    const prev: OverrideOut = current.override ?? { relevant: null, daily: null, category_key: null, updated_at: new Date().toISOString() };
    const next: OverrideOut = {
      relevant: "relevant" in body ? body.relevant : prev.relevant,
      daily: "daily" in body ? body.daily : prev.daily,
      category_key: "category_key" in body ? body.category_key : prev.category_key,
      updated_at: new Date().toISOString(),
    };
    if (next.relevant === false && next.daily === true) {
      return json({ detail: 'an article cannot be marked "important" without being "relevant"' }, 422);
    }
    const allNull = next.relevant === null && next.daily === null && next.category_key === null;
    const updated = this.recomputeEffective({ ...current, override: allNull ? null : next });
    this.evaluations[id] = updated;
    return json(updated);
  }

  private deleteOverride(id: number): Response {
    if (!this.find(id)) return json({ detail: "article not found" }, 404);
    const current = this.evaluationOf(id);
    const updated = this.recomputeEffective({ ...current, override: null });
    this.evaluations[id] = updated;
    return json(updated);
  }

  private reevaluate(id: number): Response {
    const article = this.find(id);
    if (!article) return json({ detail: "article not found" }, 404);
    if (!this.aiStatusData.ollama.reachable || !this.aiStatusData.ollama.model_installed) {
      return json({ detail: this.aiStatusData.ollama.error ?? "model unavailable" }, 503);
    }
    const current = this.evaluationOf(id);
    const updated = this.recomputeEffective({
      ...current,
      ai: {
        category_key: "quantum_physics",
        relevance_score: 8,
        importance_score: 5,
        relevant: true,
        daily: false,
        reason: "Simulated re-evaluation.",
        model: this.aiStatusData.ollama.model,
        prompt_version: "evaluate_v0:abc",
        evaluated_at: new Date().toISOString(),
      },
    });
    this.evaluations[id] = updated;
    return json(updated);
  }

  private inFolder(article: ArticleOut, folderId: number): boolean {
    return article.sources.some((ref) => this.sources.find((s) => s.id === ref.id)?.folder_id === folderId);
  }

  private filterCommon(items: ArticleOut[], params: URLSearchParams): ArticleOut[] {
    let result = items;
    const sourceId = params.get("source_id");
    const folderId = params.get("folder_id");
    if (sourceId) result = result.filter((a) => a.sources.some((ref) => ref.id === Number(sourceId)));
    if (folderId) result = result.filter((a) => this.inFolder(a, Number(folderId)));
    if (params.get("unread") === "true") result = result.filter((a) => !a.is_read);
    if (params.get("favorites") === "true") result = result.filter((a) => a.is_favorite);
    const q = params.get("q");
    if (q) result = result.filter((a) => fold(`${a.title} ${a.description ?? ""}`).includes(fold(q)));
    return result;
  }

  private listArticles(params: URLSearchParams): Response {
    let items = this.articles.filter((article) => params.get("include_duplicates") === "true" || !this.hidden.has(article.id));
    items = this.filterCommon(items, params);
    const category = params.get("category");
    if (category) items = items.filter((a) => this.evaluationOf(a.id).category_key === category);
    const status = params.get("status");
    if (status === "relevant") items = items.filter((a) => this.evaluationOf(a.id).relevant);
    else if (status === "daily") items = items.filter((a) => this.evaluationOf(a.id).daily);
    const limit = Number(params.get("limit") ?? 50);
    const offset = Number(params.get("cursor") ?? 0);
    const page = items.slice(offset, offset + limit);
    return json({ items: page.map((a) => ({ ...a })), next_cursor: offset + limit < items.length ? String(offset + limit) : null });
  }

  private relevantArticles(params: URLSearchParams): ArticleOut[] {
    let items = this.articles.filter((a) => !this.hidden.has(a.id) && this.evaluationOf(a.id).relevant);
    items = this.filterCommon(items, params);
    return items;
  }

  private selectedAt(ev: ArticleEvaluation): string | null {
    if (ev.override) return ev.override.updated_at;
    return ev.ai?.evaluated_at ?? null;
  }

  private listDiscover(params: URLSearchParams): Response {
    let items = this.relevantArticles(params);
    const category = params.get("category");
    if (category) {
      items = items.filter((a) => {
        const key = this.evaluationOf(a.id).category_key;
        return category === "none" ? key === null : key === category;
      });
    }
    const selectedOn = params.get("selected_on");
    if (selectedOn) {
      items = items.filter((a) => this.selectedAt(this.evaluationOf(a.id))?.slice(0, 10) === selectedOn);
    }
    const limit = Number(params.get("limit") ?? 50);
    const offset = Number(params.get("cursor") ?? 0);
    const page = items.slice(offset, offset + limit).map((a) => {
      const ev = this.evaluationOf(a.id);
      return {
        ...a,
        category_key: ev.category_key,
        category_label: ev.category_label,
        daily_section: ev.daily_section,
        relevance_score: ev.ai?.relevance_score ?? null,
        importance_score: ev.ai?.importance_score ?? null,
        reason: ev.ai?.reason ?? null,
        selected_at: this.selectedAt(ev),
        has_override: ev.override !== null,
      };
    });
    return json({ items: page, next_cursor: offset + limit < items.length ? String(offset + limit) : null });
  }

  private discoverCategories(params: URLSearchParams) {
    const counts = new Map<string | null, number>();
    for (const article of this.relevantArticles(params)) {
      const key = this.evaluationOf(article.id).category_key;
      counts.set(key, (counts.get(key) ?? 0) + 1);
    }
    const out = this.categories
      .filter((c) => counts.has(c.key))
      .map((c) => ({ key: c.key, label: c.label, daily_section: c.daily_section, count: counts.get(c.key)! }));
    if (counts.has(null)) {
      out.push({ key: null as unknown as string, label: "Uncategorized", daily_section: null, count: counts.get(null)! });
    }
    return out;
  }

  private discoverDays() {
    const counts = new Map<string, number>();
    for (const article of this.articles) {
      if (this.hidden.has(article.id)) continue;
      const ev = this.evaluationOf(article.id);
      if (!ev.relevant) continue;
      const day = this.selectedAt(ev)?.slice(0, 10);
      if (day) counts.set(day, (counts.get(day) ?? 0) + 1);
    }
    return [...counts.entries()]
      .sort(([a], [b]) => b.localeCompare(a))
      .map(([day, count]) => ({ day, count }));
  }

  private listDailyIssues(): DailyIssueSummary[] {
    return [...this.dailyIssueList]
      .sort((a, b) => b.issue_date.localeCompare(a.issue_date) || b.revision - a.revision)
      .map((issue) => ({
        id: issue.id,
        issue_date: issue.issue_date,
        revision: issue.revision,
        generated_at: issue.generated_at,
        item_count: issue.sections.reduce((sum, sec) => sum + sec.items.length, 0),
        has_html: issue.has_html,
        exported_path: issue.exported_path,
      }));
  }

  private hydrateDaily(issue: DailyIssueDetail): DailyIssueDetail {
    return {
      ...issue,
      sections: issue.sections.map((section) => ({
        ...section,
        items: section.items.map((item) => {
          const live = this.find(item.id);
          return live ? { ...item, is_read: live.is_read, is_favorite: live.is_favorite } : item;
        }),
      })),
    };
  }

  private generateDaily(): Response {
    const picked = this.articles.filter((a) => !this.hidden.has(a.id) && this.evaluationOf(a.id).daily);
    if (picked.length === 0) {
      return json({ created: false, issue: null, message: "No articles selected for DAILY today." });
    }
    const today = new Date().toISOString().slice(0, 10);
    const revision = Math.max(0, ...this.dailyIssueList.filter((i) => i.issue_date === today).map((i) => i.revision)) + 1;
    const id = Math.max(0, ...this.dailyIssueList.map((i) => i.id)) + 1;
    const sectionsMap = new Map<string, { label: string; items: any[] }>();
    const labels: Record<string, string> = {
      world: "World",
      physics_mathematics: "Physics & Mathematics",
      scientific_breakthroughs: "Scientific Breakthroughs",
      something_different: "Something Different",
    };
    for (const article of picked) {
      const ev = this.evaluationOf(article.id);
      const secKey = ev.daily_section ?? "something_different";
      if (!sectionsMap.has(secKey)) sectionsMap.set(secKey, { label: labels[secKey] ?? secKey, items: [] });
      const group = sectionsMap.get(secKey)!;
      group.items.push({
        id: article.id,
        title: article.title,
        description: article.description,
        url: article.url,
        published_at: article.published_at,
        first_seen_at: article.first_seen_at,
        author: article.author,
        language: article.language,
        sources: article.sources,
        is_read: article.is_read,
        is_favorite: article.is_favorite,
        section: secKey,
        rank: group.items.length + 1,
        reason_snapshot: ev.ai?.reason ?? "Manually selected for DAILY.",
        category_key: ev.category_key,
        category_label: ev.category_label,
      });
    }
    const issue: DailyIssueDetail = {
      id,
      issue_date: today,
      revision,
      generated_at: new Date().toISOString(),
      has_html: true,
      exported_path: null,
      sections: [...sectionsMap.entries()].map(([key, value]) => ({ key, label: value.label, items: value.items })),
    };
    this.dailyIssueList.push(issue);
    return json({
      created: true,
      issue: this.hydrateDaily(issue),
      message: `Recap for ${today}${revision > 1 ? ` (revision ${revision})` : ""} generated.`,
    });
  }

  private markRead(body: any): Response {
    let updated = 0;
    for (const article of this.articles) {
      const matches =
        body.all ||
        (body.source_id && article.sources.some((ref) => ref.id === body.source_id)) ||
        (body.folder_id && this.inFolder(article, body.folder_id));
      if (matches && !article.is_read) {
        article.is_read = true;
        updated += 1;
      }
    }
    return json({ updated });
  }

  private counts() {
    const unread = this.articles.filter((a) => !a.is_read && !this.hidden.has(a.id));
    const sources: Record<string, number> = {};
    const folders: Record<string, number> = {};
    for (const article of unread) {
      for (const ref of article.sources) sources[ref.id] = (sources[ref.id] ?? 0) + 1;
      for (const folder of this.folders) if (this.inFolder(article, folder.id)) folders[folder.id] = (folders[folder.id] ?? 0) + 1;
    }
    return { total_unread: unread.length, favorites: this.articles.filter((a) => a.is_favorite).length, sources, folders };
  }

  private folderOut(folder: FolderOut): FolderOut {
    return { ...folder, source_count: this.sources.filter((s) => s.folder_id === folder.id && !s.archived_at).length };
  }

  private sourceOut(source: SourceOut): SourceOut {
    return { ...source, article_count: this.articles.filter((a) => a.sources.some((ref) => ref.id === source.id)).length };
  }

  private runOut(id: number): Response {
    const run = this.runs.get(id);
    if (!run) return json({ detail: "run not found" }, 404);
    run.polled += 1;
    const done = run.cancelled || run.polled > this.collect.polls;
    if (done && run.polled === this.collect.polls + 1) this.collect.onFinish();
    const out: RunOut = {
      id,
      status: run.cancelled ? "cancelled" : done ? "succeeded" : "running",
      stage: done ? "done" : run.evalOnly ? "evaluate" : "collect",
      triggered_by: "manual",
      started_at: new Date().toISOString(),
      finished_at: done ? new Date().toISOString() : null,
      feeds_total: run.evalOnly ? 0 : 2,
      feeds_done: run.evalOnly ? 0 : done ? 2 : Math.min(run.polled - 1, 1),
      feeds_failed: 0,
      articles_new: run.evalOnly || !done ? 0 : this.collect.newArticles,
      articles_to_evaluate: run.evalOnly || this.collect.evaluated > 0 ? Math.max(this.collect.evaluated, 1) : 0,
      articles_evaluated: done ? this.collect.evaluated : 0,
      articles_relevant: done ? this.collect.relevant : 0,
      ollama_model: this.collect.evaluated > 0 ? this.aiStatusData.ollama.model : null,
      error: null,
      note: done ? this.collect.note : null,
      sources: [],
    };
    return json(out);
  }
}
