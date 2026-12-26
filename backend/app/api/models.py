"""API request and response models (validation + automatic OpenAPI documentation)."""
from __future__ import annotations

from typing import Annotated

from pydantic import BaseModel, BeforeValidator, ConfigDict, Field, StringConstraints, field_validator, model_validator

Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
# Lowercase BEFORE pattern validation: "FR" is accepted and stored as "fr".
Language = Annotated[
    str,
    BeforeValidator(lambda value: value.strip().lower() if isinstance(value, str) else value),
    StringConstraints(pattern=r"^[a-z]{2}(-[a-z]{2})?$"),
]


# ------------------------------------------------------------------ articles


class SourceRef(BaseModel):
    id: int
    name: str


class ArticleOut(BaseModel):
    id: int
    title: str
    description: str | None
    url: str
    published_at: str | None
    first_seen_at: str
    image_url: str | None
    author: str | None
    language: str | None
    sources: list[SourceRef]
    is_read: bool
    is_favorite: bool
    cluster_id: int | None
    duplicates_count: int = Field(description="Number of other articles on the same topic (hidden by default)")


class ArticlePage(BaseModel):
    items: list[ArticleOut]
    next_cursor: str | None = Field(description="Pass back as ?cursor= for the next page; null = end")


class DuplicateOut(BaseModel):
    id: int
    title: str
    url: str
    published_at: str | None
    sources: list[SourceRef]


class OverrideOut(BaseModel):
    relevant: bool | None
    daily: bool | None
    category_key: str | None
    updated_at: str


class AiResult(BaseModel):
    """Raw AI result for an article (before any manual override)."""

    category_key: str | None
    relevance_score: int
    importance_score: int
    relevant: bool
    daily: bool
    reason: str | None
    model: str
    prompt_version: str
    evaluated_at: str


class ArticleEvaluation(BaseModel):
    """EFFECTIVE decision (manual override takes precedence over AI), with details of both."""

    relevant: bool
    daily: bool
    category_key: str | None
    category_label: str | None
    daily_section: str | None
    ai: AiResult | None
    override: OverrideOut | None
    prefilter_status: str
    prefilter_reason: str | None


class ArticleDetail(ArticleOut):
    duplicates: list[DuplicateOut]
    evaluation: ArticleEvaluation


class ArticleStatePatch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    is_read: bool | None = None
    is_favorite: bool | None = None

    @model_validator(mode="after")
    def _at_least_one(self) -> "ArticleStatePatch":
        if self.is_read is None and self.is_favorite is None:
            raise ValueError("specify is_read and/or is_favorite")
        return self


class ArticleState(BaseModel):
    is_read: bool
    is_favorite: bool


class MarkReadRequest(BaseModel):
    """Mark all articles in scope as read. A scope is REQUIRED (or ``all: true``)."""

    model_config = ConfigDict(extra="forbid")
    source_id: int | None = None
    folder_id: int | None = None
    older_than: str | None = Field(default=None, description="ISO-8601 date: articles published before this date")
    all: bool = False

    @model_validator(mode="after")
    def _needs_a_scope(self) -> "MarkReadRequest":
        if not (self.source_id or self.folder_id or self.older_than or self.all):
            raise ValueError("specify source_id, folder_id, older_than, or all=true")
        return self


class MarkReadResult(BaseModel):
    updated: int


class Counts(BaseModel):
    total_unread: int
    favorites: int
    sources: dict[int, int] = Field(description="source_id -> unread articles")
    folders: dict[int, int] = Field(description="folder_id -> unread articles")


# ------------------------------------------------------------------ folders


class FolderOut(BaseModel):
    id: int
    name: str
    position: int
    source_count: int
    unread_count: int


class FolderCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)]


class FolderPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)] | None = None
    position: int | None = Field(default=None, ge=0)


# ------------------------------------------------------------------ sources


class SourceOut(BaseModel):
    id: int
    name: str
    feed_url: str
    site_url: str | None
    folder_id: int | None
    language: str | None
    is_active: bool
    archived_at: str | None
    last_fetched_at: str | None
    last_status: str | None
    consecutive_failures: int
    article_count: int
    unread_count: int


class SourceCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    feed_url: Annotated[str, StringConstraints(strip_whitespace=True, min_length=8, max_length=2000)]
    name: Name
    language: Language | None = None
    folder_id: int | None = None
    site_url: Annotated[str, StringConstraints(strip_whitespace=True, max_length=2000)] | None = None


class SourcePatch(BaseModel):
    """Partial update. ``folder_id: null`` removes the source from its folder."""

    model_config = ConfigDict(extra="forbid")
    name: Name | None = None
    language: Language | None = None
    folder_id: int | None = None
    is_active: bool | None = None
    archived: bool | None = Field(default=None, description="true = archive (no articles deleted); false = restore")


class PreviewRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    url: Annotated[str, StringConstraints(strip_whitespace=True, min_length=8, max_length=2000)]


class PreviewSample(BaseModel):
    title: str
    published_at: str | None


class PreviewOut(BaseModel):
    feed_url: str
    discovered_from: str | None = Field(description="Origin page if the feed URL was auto-discovered")
    title: str | None
    language: str | None
    article_count: int
    with_description: int
    latest_published_at: str | None
    sample: list[PreviewSample]
    warning: str | None
    existing_source_id: int | None
    existing_source_archived: bool = False


class OpmlImportRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    xml: str = Field(min_length=1, max_length=1_000_000)


class OpmlImportResult(BaseModel):
    added: int
    skipped: int
    invalid: int
    folders_created: int


# ------------------------------------------------------------------ collection


class CollectRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    source_ids: list[int] | None = Field(default=None, description="Limit collection to these sources (default: all)")
    evaluate: bool = Field(default=False, description="Evaluate articles afterward with AI (skipped with a note if Ollama is offline)")


class EvaluateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    limit: int | None = Field(default=None, ge=1, le=1000, description="Max articles to evaluate (default: settings cap)")


class CollectStarted(BaseModel):
    run_id: int


class RunSourceOut(BaseModel):
    source_id: int
    name: str
    status: str
    http_status: int | None
    new_articles: int
    error: str | None
    duration_ms: int | None


class RunOut(BaseModel):
    id: int
    status: str
    stage: str | None
    triggered_by: str
    started_at: str
    finished_at: str | None
    feeds_total: int
    feeds_done: int
    feeds_failed: int
    articles_new: int
    articles_to_evaluate: int
    articles_evaluated: int
    articles_relevant: int
    ollama_model: str | None
    error: str | None = Field(description="Reason for failure")
    note: str | None = Field(description="Non-fatal note (e.g. evaluation skipped: Ollama unreachable)")
    sources: list[RunSourceOut]


class Health(BaseModel):
    status: str
    schema_version: int
    collecting: bool


# ------------------------------------------------------------------ AI and DISCOVER


class OllamaStatus(BaseModel):
    reachable: bool
    model: str
    model_installed: bool
    error: str | None


class AiStatus(BaseModel):
    ollama: OllamaStatus
    profile_version: int
    prompt_version: str
    freshness_days: int
    pending: int = Field(description="Recent articles to evaluate (new, edited, or stale)")
    up_to_date: int
    given_up: int = Field(description="Articles skipped after repeated failures (retried if anything changes)")
    rejected: int = Field(description="Articles rejected by prefilter (still visible in FEED)")
    relevance_threshold: int
    importance_threshold: int


class OverridePut(BaseModel):
    """Manual override. Omitted fields are unchanged; explicit ``null`` clears it; clearing all reverts to AI."""

    model_config = ConfigDict(extra="forbid")
    relevant: bool | None = None
    daily: bool | None = None
    category_key: str | None = None

    @model_validator(mode="after")
    def _valid(self) -> "OverridePut":
        if not self.model_fields_set:
            raise ValueError("specify relevant, daily, and/or category_key")
        if self.relevant is False and self.daily is True:
            raise ValueError('an article cannot be marked "important" without being "relevant"')
        return self


class DiscoverItem(ArticleOut):
    category_key: str | None
    category_label: str | None
    daily_section: str | None
    relevance_score: int | None
    importance_score: int | None
    reason: str | None
    selected_at: str | None = Field(description="Selection timestamp (AI evaluation or manual override)")
    has_override: bool


class DiscoverPage(BaseModel):
    items: list[DiscoverItem]
    next_cursor: str | None


class CategoryOut(BaseModel):
    key: str
    label: str
    daily_section: str | None


class CategoryCount(BaseModel):
    key: str | None
    label: str
    daily_section: str | None
    count: int


class DiscoverDay(BaseModel):
    day: str = Field(description="Selection day (UTC), YYYY-MM-DD")
    count: int


# ------------------------------------------------------------------ DAILY


class DailyIssueSummary(BaseModel):
    id: int
    issue_date: str
    revision: int
    generated_at: str
    item_count: int
    has_html: bool
    exported_path: str | None


class DailyIssueItemOut(BaseModel):
    id: int
    title: str
    description: str | None
    url: str
    published_at: str | None
    first_seen_at: str
    author: str | None
    language: str | None
    sources: list[SourceRef]
    is_read: bool
    is_favorite: bool
    section: str
    rank: int
    reason_snapshot: str | None
    category_key: str | None
    category_label: str | None


class DailySectionOut(BaseModel):
    key: str
    label: str
    items: list[DailyIssueItemOut]


class DailyIssueDetail(BaseModel):
    id: int
    issue_date: str
    revision: int
    generated_at: str
    has_html: bool
    exported_path: str | None
    sections: list[DailySectionOut]


class DailyGenerateResult(BaseModel):
    created: bool
    issue: DailyIssueDetail | None
    message: str


class DailyExportResult(BaseModel):
    configured: bool
    exported: bool
    exported_path: str | None
    message: str


# ------------------------------------------------------------------ Settings & profile


class SettingsOut(BaseModel):
    profile: str
    relevance_min_for_discover: int
    importance_min_for_daily: int
    max_world: int
    max_physics_mathematics: int
    max_scientific_breakthroughs: int
    max_something_different: int
    icloud_dir: str
    ollama_model: str
    available_models: list[str]


class SettingsPut(BaseModel):
    model_config = ConfigDict(extra="forbid")
    profile: str | None = Field(default=None, min_length=1, max_length=20000)
    relevance_min_for_discover: int | None = Field(default=None, ge=0, le=10)
    importance_min_for_daily: int | None = Field(default=None, ge=0, le=10)
    max_world: int | None = Field(default=None, ge=0, le=50)
    max_physics_mathematics: int | None = Field(default=None, ge=0, le=50)
    max_scientific_breakthroughs: int | None = Field(default=None, ge=0, le=50)
    max_something_different: int | None = Field(default=None, ge=0, le=50)
    icloud_dir: str | None = Field(default=None, max_length=1000)
    ollama_model: str | None = Field(default=None, min_length=1, max_length=120)

    @field_validator("profile")
    @classmethod
    def _profile_not_blank(cls, value: str | None) -> str | None:
        if value is not None and not value.strip():
            raise ValueError("profile cannot be blank")
        return value

    @field_validator("icloud_dir")
    @classmethod
    def _icloud_dir_no_control_chars(cls, value: str | None) -> str | None:
        if value is not None and any(ord(c) < 0x20 or ord(c) == 0x7f for c in value):
            raise ValueError("icloud_dir cannot contain control characters")
        return value

    @field_validator("ollama_model")
    @classmethod
    def _ollama_model_valid(cls, value: str | None) -> str | None:
        if value is None:
            return None
        if any(ord(c) < 0x20 or ord(c) == 0x7f for c in value):
            raise ValueError("ollama_model cannot contain control characters")
        if not value.strip():
            raise ValueError("ollama_model cannot be blank")
        return value
