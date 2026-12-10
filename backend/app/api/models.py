"""Modèles de requêtes et de réponses de l'API (validation + documentation automatique)."""
from __future__ import annotations

import re
from typing import Annotated

from pydantic import BaseModel, BeforeValidator, ConfigDict, Field, StringConstraints, model_validator

Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
# Mise en minuscules AVANT la vérification du motif : « FR » est accepté et enregistré « fr ».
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
    duplicates_count: int = Field(description="Nombre d'autres articles du même sujet (masqués par défaut)")


class ArticlePage(BaseModel):
    items: list[ArticleOut]
    next_cursor: str | None = Field(description="À repasser dans ?cursor= pour la page suivante ; null = fin")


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
    """Résultat brut de l'IA pour un article (avant toute décision manuelle)."""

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
    """Décision EFFECTIVE (la décision manuelle prime sur l'IA), avec le détail de l'une et de l'autre."""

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
            raise ValueError("indiquez is_read et/ou is_favorite")
        return self


class ArticleState(BaseModel):
    is_read: bool
    is_favorite: bool


class MarkReadRequest(BaseModel):
    """Marque comme lus tous les articles du périmètre. Un périmètre est OBLIGATOIRE (ou ``all: true``)."""

    model_config = ConfigDict(extra="forbid")
    source_id: int | None = None
    folder_id: int | None = None
    older_than: str | None = Field(default=None, description="Date ISO-8601 : articles parus avant cette date")
    all: bool = False

    @model_validator(mode="after")
    def _needs_a_scope(self) -> "MarkReadRequest":
        if not (self.source_id or self.folder_id or self.older_than or self.all):
            raise ValueError("précisez source_id, folder_id, older_than ou all=true")
        return self


class MarkReadResult(BaseModel):
    updated: int


class Counts(BaseModel):
    total_unread: int
    favorites: int
    sources: dict[int, int] = Field(description="id de source -> articles non lus")
    folders: dict[int, int] = Field(description="id de dossier -> articles non lus")


# ------------------------------------------------------------------ dossiers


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
    """Modification partielle. ``folder_id: null`` retire la source de son dossier."""

    model_config = ConfigDict(extra="forbid")
    name: Name | None = None
    language: Language | None = None
    folder_id: int | None = None
    is_active: bool | None = None
    archived: bool | None = Field(default=None, description="true = archiver (jamais d'article supprimé) ; false = restaurer")


class PreviewRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    url: Annotated[str, StringConstraints(strip_whitespace=True, min_length=8, max_length=2000)]


class PreviewSample(BaseModel):
    title: str
    published_at: str | None


class PreviewOut(BaseModel):
    feed_url: str
    discovered_from: str | None = Field(description="Page d'origine si l'adresse du flux a été trouvée automatiquement")
    title: str | None
    language: str | None
    article_count: int
    with_description: int
    latest_published_at: str | None
    sample: list[PreviewSample]
    warning: str | None
    existing_source_id: int | None


# ------------------------------------------------------------------ collecte


class CollectRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    source_ids: list[int] | None = Field(default=None, description="Limite la collecte à ces sources (défaut : toutes)")
    evaluate: bool = Field(default=False, description="Évaluer ensuite les articles par l'IA (ignoré avec une remarque si Ollama est absent)")


class EvaluateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    limit: int | None = Field(default=None, ge=1, le=1000, description="Nombre maximal d'articles à évaluer (défaut : plafond des réglages)")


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
    error: str | None = Field(description="Cause d'un échec")
    note: str | None = Field(description="Remarque non fatale (par ex. évaluation ignorée : Ollama injoignable)")
    sources: list[RunSourceOut]


class Health(BaseModel):
    status: str
    schema_version: int
    collecting: bool


# ------------------------------------------------------------------ IA et DISCOVER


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
    pending: int = Field(description="Articles récents à évaluer (nouveaux, corrigés ou périmés)")
    up_to_date: int
    given_up: int = Field(description="Articles abandonnés après des échecs répétés (réessayés si quelque chose change)")
    rejected: int = Field(description="Articles écartés par le préfiltre (toujours visibles dans FEED)")
    relevance_threshold: int
    importance_threshold: int


class OverridePut(BaseModel):
    """Décision manuelle. Un champ absent est inchangé ; ``null`` explicite le retire ; tout retiré = retour à l'IA."""

    model_config = ConfigDict(extra="forbid")
    relevant: bool | None = None
    daily: bool | None = None
    category_key: str | None = None

    @model_validator(mode="after")
    def _valid(self) -> "OverridePut":
        if not self.model_fields_set:
            raise ValueError("indiquez relevant, daily et/ou category_key")
        if self.relevant is False and self.daily is True:
            raise ValueError("un article ne peut pas être « important » sans être « pertinent »")
        return self


class DiscoverItem(ArticleOut):
    category_key: str | None
    category_label: str | None
    daily_section: str | None
    relevance_score: int | None
    importance_score: int | None
    reason: str | None
    selected_at: str | None = Field(description="Date de sélection (évaluation par l'IA, ou décision manuelle)")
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
    day: str = Field(description="Jour de sélection (UTC), AAAA-MM-JJ")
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


# ------------------------------------------------------------------ Réglages & profil


class SettingsOut(BaseModel):
    profile: str
    relevance_min_for_discover: int
    importance_min_for_daily: int
    max_world: int
    max_physics_mathematics: int
    max_scientific_breakthroughs: int
    max_something_different: int
    icloud_dir: str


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
