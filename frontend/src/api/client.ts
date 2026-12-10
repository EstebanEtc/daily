import type {
  AiStatus, ArticleDetail, ArticleEvaluation, ArticlePage, ArticleState, ArticleStatePatch, CategoryCount,
  CategoryOut, CollectRequest, CollectStarted, Counts, DailyExportResult, DailyGenerateResult, DailyIssueDetail,
  DailyIssueSummary, DiscoverDay, DiscoverPage, EvaluateRequest, FeedStatus, FolderCreate, FolderOut, FolderPatch,
  Health, MarkReadRequest, MarkReadResult, OverridePut, Period, PreviewOut, RunOut, SettingsOut, SettingsPut,
  SourceCreate, SourceOut, SourcePatch,
} from "./types";

/** Erreur de l'API (ou réseau : status 0). ``message`` est déjà lisible par l'utilisateur. */
export class ApiError extends Error {
  readonly status: number;
  readonly detail: unknown;

  constructor(status: number, message: string, detail?: unknown) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.detail = detail;
  }
}

let baseUrl: string = (import.meta.env?.VITE_API_BASE as string | undefined) ?? "";

/** Permet de pointer le client vers une autre adresse (tests d'intégration contre un vrai serveur). */
export function configureApi(options: { baseUrl?: string }): void {
  if (options.baseUrl !== undefined) baseUrl = options.baseUrl;
}

/** Transforme le champ « detail » d'une erreur FastAPI en phrase lisible. */
export function describeDetail(detail: unknown, fallback: string): string {
  if (typeof detail === "string" && detail) return detail;
  if (Array.isArray(detail)) {
    const messages = detail
      .map((item) => (item && typeof item === "object" && "msg" in item ? String((item as { msg: unknown }).msg) : ""))
      .filter(Boolean)
      .map((message) => message.replace(/^Value error, /, ""));
    if (messages.length) return messages.join(" ; ");
  }
  if (detail && typeof detail === "object" && "message" in detail) {
    const message = (detail as { message: unknown }).message;
    if (typeof message === "string" && message) return message;
  }
  return fallback;
}

async function request<T>(method: "GET" | "POST" | "PUT" | "PATCH" | "DELETE", path: string, body?: unknown, signal?: AbortSignal): Promise<T> {
  let response: Response;
  try {
    response = await fetch(baseUrl + path, {
      method,
      signal,
      headers: body !== undefined ? { "Content-Type": "application/json" } : undefined,
      body: body !== undefined ? JSON.stringify(body) : undefined,
    });
  } catch (error) {
    // Annulation volontaire (changement de filtre, démontage) : ce n'est pas une panne réseau. On teste le NOM de
    // l'erreur et non sa classe : l'erreur peut venir d'un autre contexte JavaScript (iframe, jsdom).
    if (typeof error === "object" && error !== null && (error as { name?: unknown }).name === "AbortError") throw error;
    throw new ApiError(0, "Impossible de joindre DAILY. L'application est-elle lancée ?");
  }
  if (response.status === 204) return undefined as T;

  const text = await response.text();
  let payload: unknown = null;
  if (text) {
    try {
      payload = JSON.parse(text);
    } catch {
      payload = text;
    }
  }
  if (!response.ok) {
    const detail = payload && typeof payload === "object" && "detail" in payload ? (payload as { detail: unknown }).detail : payload;
    throw new ApiError(response.status, describeDetail(detail, `Erreur ${response.status}`), detail);
  }
  return payload as T;
}

export interface ArticleQuery {
  sourceId?: number;
  folderId?: number;
  unread?: boolean;
  favorites?: boolean;
  period?: Period;
  category?: string;
  status?: FeedStatus;
  q?: string;
  includeDuplicates?: boolean;
  limit?: number;
  cursor?: string | null;
}

export interface DiscoverQuery {
  category?: string;            // clé de catégorie, ou « none » pour les articles sans catégorie
  sourceId?: number;
  period?: Period;
  selectedOn?: string;          // AAAA-MM-JJ (historique des sélections)
  q?: string;
  unread?: boolean;
  favorites?: boolean;
  limit?: number;
  cursor?: string | null;
}

export type DiscoverFilters = Pick<DiscoverQuery, "sourceId" | "period" | "unread" | "favorites">;

function filterParams(query: DiscoverFilters): URLSearchParams {
  const params = new URLSearchParams();
  if (query.sourceId !== undefined) params.set("source_id", String(query.sourceId));
  if (query.period) params.set("period", query.period);
  if (query.unread) params.set("unread", "true");
  if (query.favorites) params.set("favorites", "true");
  return params;
}

export function discoverParams(query: DiscoverQuery): URLSearchParams {
  const params = filterParams(query);
  if (query.category) params.set("category", query.category);
  if (query.selectedOn) params.set("selected_on", query.selectedOn);
  if (query.q && query.q.trim()) params.set("q", query.q.trim());
  params.set("limit", String(query.limit ?? 50));
  if (query.cursor) params.set("cursor", query.cursor);
  return params;
}

export function articlesPath(query: ArticleQuery): string {
  const params = new URLSearchParams();
  if (query.sourceId !== undefined) params.set("source_id", String(query.sourceId));
  if (query.folderId !== undefined) params.set("folder_id", String(query.folderId));
  if (query.unread) params.set("unread", "true");
  if (query.favorites) params.set("favorites", "true");
  if (query.period) params.set("period", query.period);
  if (query.category) params.set("category", query.category);
  if (query.status) params.set("status", query.status);
  if (query.q && query.q.trim()) params.set("q", query.q.trim());
  if (query.includeDuplicates) params.set("include_duplicates", "true");
  params.set("limit", String(query.limit ?? 50));
  if (query.cursor) params.set("cursor", query.cursor);
  return `/api/articles?${params}`;
}

export const api = {
  health: () => request<Health>("GET", "/api/health"),
  articles: (query: ArticleQuery, signal?: AbortSignal) => request<ArticlePage>("GET", articlesPath(query), undefined, signal),
  article: (id: number, signal?: AbortSignal) => request<ArticleDetail>("GET", `/api/articles/${id}`, undefined, signal),
  patchState: (id: number, patch: ArticleStatePatch) => request<ArticleState>("PATCH", `/api/articles/${id}/state`, patch),
  markRead: (scope: MarkReadRequest) => request<MarkReadResult>("POST", "/api/articles/mark-read", scope),
  counts: () => request<Counts>("GET", "/api/counts"),

  folders: () => request<FolderOut[]>("GET", "/api/folders"),
  createFolder: (name: string) => request<FolderOut>("POST", "/api/folders", { name } satisfies FolderCreate),
  patchFolder: (id: number, patch: FolderPatch) => request<FolderOut>("PATCH", `/api/folders/${id}`, patch),
  deleteFolder: (id: number) => request<void>("DELETE", `/api/folders/${id}`),

  sources: (includeArchived = false) =>
    request<SourceOut[]>("GET", `/api/sources${includeArchived ? "?include_archived=true" : ""}`),
  previewSource: (url: string) => request<PreviewOut>("POST", "/api/sources/preview", { url }),
  createSource: (body: SourceCreate) => request<SourceOut>("POST", "/api/sources", body),
  patchSource: (id: number, patch: SourcePatch) => request<SourceOut>("PATCH", `/api/sources/${id}`, patch),
  archiveSource: (id: number) => request<void>("DELETE", `/api/sources/${id}`),

  /** ``evaluate`` : évaluer aussi les articles par l'IA après la collecte (ignoré, avec une remarque, si Ollama est absent). */
  startCollect: (sourceIds?: number[], options: { evaluate?: boolean } = {}) => {
    const body: CollectRequest = {};
    if (sourceIds) body.source_ids = sourceIds;
    if (options.evaluate) body.evaluate = true;
    return request<CollectStarted>("POST", "/api/runs/collect", Object.keys(body).length ? body : undefined);
  },
  run: (id: number) => request<RunOut>("GET", `/api/runs/${id}`),
  cancelRun: (id: number) => request<CollectStarted>("POST", `/api/runs/${id}/cancel`),

  aiStatus: () => request<AiStatus>("GET", "/api/ai/status"),
  startEvaluate: (limit?: number) =>
    request<CollectStarted>("POST", "/api/runs/evaluate", limit ? ({ limit } satisfies EvaluateRequest) : undefined),
  putOverride: (id: number, body: OverridePut) => request<ArticleEvaluation>("PUT", `/api/articles/${id}/override`, body),
  deleteOverride: (id: number) => request<ArticleEvaluation>("DELETE", `/api/articles/${id}/override`),
  reevaluate: (id: number) => request<ArticleEvaluation>("POST", `/api/articles/${id}/reevaluate`),

  discover: (query: DiscoverQuery, signal?: AbortSignal) =>
    request<DiscoverPage>("GET", `/api/discover?${discoverParams(query)}`, undefined, signal),
  categories: () => request<CategoryOut[]>("GET", "/api/categories"),
  discoverCategories: (filters: DiscoverFilters = {}) =>
    request<CategoryCount[]>("GET", `/api/discover/categories?${filterParams(filters)}`),
  discoverDays: (limit = 30) => request<DiscoverDay[]>("GET", `/api/discover/days?limit=${limit}`),

  dailyIssues: (limit = 60) => request<DailyIssueSummary[]>("GET", `/api/daily/issues?limit=${limit}`),
  dailyIssue: (id: number, signal?: AbortSignal) => request<DailyIssueDetail>("GET", `/api/daily/issues/${id}`, undefined, signal),
  generateDaily: () => request<DailyGenerateResult>("POST", "/api/daily/generate"),
  exportDaily: (id: number) => request<DailyExportResult>("POST", `/api/daily/issues/${id}/export`),

  settings: () => request<SettingsOut>("GET", "/api/settings"),
  saveSettings: (body: SettingsPut) => request<SettingsOut>("PUT", "/api/settings", body),
};

export function dailyHtmlUrl(issueId: number): string {
  return `${baseUrl}/api/daily/issues/${issueId}/html`;
}
