// API types. They mirror the Pydantic models in backend/app/api/models.py field for field:
// a Python test (test_frontend_contract.py) verifies that they do not diverge.

export interface SourceRef {
  id: number;
  name: string;
}

export interface ArticleOut {
  id: number;
  title: string;
  description: string | null;
  url: string;
  published_at: string | null;
  first_seen_at: string;
  image_url: string | null;
  author: string | null;
  language: string | null;
  sources: SourceRef[];
  is_read: boolean;
  is_favorite: boolean;
  cluster_id: number | null;
  duplicates_count: number;
}

export interface ArticlePage {
  items: ArticleOut[];
  next_cursor: string | null;
}

export interface DuplicateOut {
  id: number;
  title: string;
  url: string;
  published_at: string | null;
  sources: SourceRef[];
}

export interface OverrideOut {
  relevant: boolean | null;
  daily: boolean | null;
  category_key: string | null;
  updated_at: string;
}

export interface AiResult {
  category_key: string | null;
  relevance_score: number;
  importance_score: number;
  relevant: boolean;
  daily: boolean;
  reason: string | null;
  model: string;
  prompt_version: string;
  evaluated_at: string;
}

export interface ArticleEvaluation {
  relevant: boolean;
  daily: boolean;
  category_key: string | null;
  category_label: string | null;
  daily_section: string | null;
  ai: AiResult | null;
  override: OverrideOut | null;
  prefilter_status: string;
  prefilter_reason: string | null;
}

export interface ArticleDetail extends ArticleOut {
  duplicates: DuplicateOut[];
  evaluation: ArticleEvaluation;
}

export interface ArticleStatePatch {
  is_read?: boolean | null;
  is_favorite?: boolean | null;
}

export interface ArticleState {
  is_read: boolean;
  is_favorite: boolean;
}

export interface MarkReadRequest {
  source_id?: number | null;
  folder_id?: number | null;
  older_than?: string | null;
  all?: boolean;
}

export interface MarkReadResult {
  updated: number;
}

export interface Counts {
  total_unread: number;
  favorites: number;
  sources: Record<string, number>;
  folders: Record<string, number>;
}

export interface FolderOut {
  id: number;
  name: string;
  position: number;
  source_count: number;
  unread_count: number;
}

export interface FolderCreate {
  name: string;
}

export interface FolderPatch {
  name?: string | null;
  position?: number | null;
}

export interface SourceOut {
  id: number;
  name: string;
  feed_url: string;
  site_url: string | null;
  folder_id: number | null;
  language: string | null;
  is_active: boolean;
  archived_at: string | null;
  last_fetched_at: string | null;
  last_status: string | null;
  consecutive_failures: number;
  article_count: number;
  unread_count: number;
}

export interface SourceCreate {
  feed_url: string;
  name: string;
  language?: string | null;
  folder_id?: number | null;
  site_url?: string | null;
}

export interface SourcePatch {
  name?: string | null;
  language?: string | null;
  folder_id?: number | null;
  is_active?: boolean | null;
  archived?: boolean | null;
}

export interface PreviewRequest {
  url: string;
}

export interface PreviewSample {
  title: string;
  published_at: string | null;
}

export interface PreviewOut {
  feed_url: string;
  discovered_from: string | null;
  title: string | null;
  language: string | null;
  article_count: number;
  with_description: number;
  latest_published_at: string | null;
  sample: PreviewSample[];
  warning: string | null;
  existing_source_id: number | null;
  existing_source_archived: boolean;
}

export interface CollectRequest {
  source_ids?: number[] | null;
  evaluate?: boolean;
}

export interface EvaluateRequest {
  limit?: number | null;
}

export interface CollectStarted {
  run_id: number;
}

export interface RunSourceOut {
  source_id: number;
  name: string;
  status: string;
  http_status: number | null;
  new_articles: number;
  error: string | null;
  duration_ms: number | null;
}

export interface RunOut {
  id: number;
  status: string;
  stage: string | null;
  triggered_by: string;
  started_at: string;
  finished_at: string | null;
  feeds_total: number;
  feeds_done: number;
  feeds_failed: number;
  articles_new: number;
  articles_to_evaluate: number;
  articles_evaluated: number;
  articles_relevant: number;
  ollama_model: string | null;
  error: string | null;
  note: string | null;
  sources: RunSourceOut[];
}

export interface Health {
  status: string;
  schema_version: number;
  collecting: boolean;
}

export interface OllamaStatus {
  reachable: boolean;
  model: string;
  model_installed: boolean;
  error: string | null;
}

export interface AiStatus {
  ollama: OllamaStatus;
  profile_version: number;
  prompt_version: string;
  freshness_days: number;
  pending: number;
  up_to_date: number;
  given_up: number;
  rejected: number;
  relevance_threshold: number;
  importance_threshold: number;
}

export interface OverridePut {
  relevant?: boolean | null;
  daily?: boolean | null;
  category_key?: string | null;
}

export interface DiscoverItem extends ArticleOut {
  category_key: string | null;
  category_label: string | null;
  daily_section: string | null;
  relevance_score: number | null;
  importance_score: number | null;
  reason: string | null;
  selected_at: string | null;
  has_override: boolean;
}

export interface DiscoverPage {
  items: DiscoverItem[];
  next_cursor: string | null;
}

export interface CategoryOut {
  key: string;
  label: string;
  daily_section: string | null;
}

export interface CategoryCount {
  key: string | null;
  label: string;
  daily_section: string | null;
  count: number;
}

export interface DiscoverDay {
  day: string;
  count: number;
}

export interface DailyIssueSummary {
  id: number;
  issue_date: string;
  revision: number;
  generated_at: string;
  item_count: number;
  has_html: boolean;
  exported_path: string | null;
}

export interface DailyIssueItemOut {
  id: number;
  title: string;
  description: string | null;
  url: string;
  published_at: string | null;
  first_seen_at: string;
  author: string | null;
  language: string | null;
  sources: SourceRef[];
  is_read: boolean;
  is_favorite: boolean;
  section: string;
  rank: number;
  reason_snapshot: string | null;
  category_key: string | null;
  category_label: string | null;
}

export interface DailySectionOut {
  key: string;
  label: string;
  items: DailyIssueItemOut[];
}

export interface DailyIssueDetail {
  id: number;
  issue_date: string;
  revision: number;
  generated_at: string;
  has_html: boolean;
  exported_path: string | null;
  sections: DailySectionOut[];
}

export interface DailyGenerateResult {
  created: boolean;
  issue: DailyIssueDetail | null;
  message: string;
}

export interface DailyExportResult {
  configured: boolean;
  exported: boolean;
  exported_path: string | null;
  message: string;
}

export interface OpmlImportRequest {
  xml: string;
}

export interface OpmlImportResult {
  added: number;
  skipped: number;
  invalid: number;
  folders_created: number;
}

export interface SettingsOut {
  profile: string;
  relevance_min_for_discover: number;
  importance_min_for_daily: number;
  max_world: number;
  max_physics_mathematics: number;
  max_scientific_breakthroughs: number;
  max_something_different: number;
  icloud_dir: string;
  ollama_model: string;
  available_models: string[];
}

export interface SettingsPut {
  profile?: string | null;
  relevance_min_for_discover?: number | null;
  importance_min_for_daily?: number | null;
  max_world?: number | null;
  max_physics_mathematics?: number | null;
  max_scientific_breakthroughs?: number | null;
  max_something_different?: number | null;
  icloud_dir?: string | null;
  ollama_model?: string;
}

export type FeedStatus = "relevant" | "daily";

export type Period = "24h" | "7d" | "30d";
