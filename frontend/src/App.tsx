import { useCallback, useEffect, useRef, useState } from "react";
import { api } from "./api/client";
import type { ArticleEvaluation, ArticleOut, DailyIssueItemOut, MarkReadRequest } from "./api/types";
import { ArticleList } from "./components/ArticleList";
import { ArticleReader } from "./components/ArticleReader";
import { DailyPage } from "./components/DailyPage";
import { DiscoverFilterBar } from "./components/DiscoverFilterBar";
import { FilterBar } from "./components/FilterBar";
import { SettingsPage } from "./components/SettingsPage";
import { Sidebar } from "./components/Sidebar";
import { SourcesPage } from "./components/SourcesPage";
import { Toasts } from "./components/Toasts";
import { useAiStatus } from "./hooks/useAiStatus";
import { useArticleDetail } from "./hooks/useArticleDetail";
import { useCollect } from "./hooks/useCollect";
import { useDaily } from "./hooks/useDaily";
import { useDebounced } from "./hooks/useDebounced";
import { useDiscover } from "./hooks/useDiscover";
import { useFeed } from "./hooks/useFeed";
import { useHashRoute } from "./hooks/useHashRoute";
import { useShortcuts } from "./hooks/useShortcuts";
import { useSidebarData } from "./hooks/useSidebarData";
import { useTheme } from "./hooks/useTheme";
import { useToasts } from "./hooks/useToasts";
import { errorMessage } from "./lib/errors";
import { isSafeUrl, plural } from "./lib/format";
import { DEFAULT_ROUTE, discoverKey, feedKey, type Route } from "./lib/route";

interface AppProps {
  /** Collection polling interval, in ms (reduced in tests). */
  pollIntervalMs?: number;
  /** Delay before applying search input, in ms (reduced in tests). */
  searchDebounceMs?: number;
}

export default function App({ pollIntervalMs = 1000, searchDebounceMs = 300 }: AppProps) {
  const [route, navigate] = useHashRoute();
  const sidebar = useSidebarData();
  const { theme, toggleTheme } = useTheme();
  const { aiStatus, refresh: refreshAiStatus } = useAiStatus();
  const toasts = useToasts();
  const [version, setVersion] = useState(0);
  const [discoverCategoriesTick, setDiscoverCategoriesTick] = useState(0);
  const feed = useFeed(route, version);
  const discover = useDiscover(route, version, 50, discoverCategoriesTick);
  const daily = useDaily(route.page === "daily", route.issueId);
  const [selectedId, setSelectedId] = useState<number | null>(null);
  const [drawerOpen, setDrawerOpen] = useState(false);
  const [evaluationBusy, setEvaluationBusy] = useState(false);
  const searchRef = useRef<HTMLInputElement | null>(null);
  const routePageRef = useRef(route.page);
  routePageRef.current = route.page;

  const { refresh: refreshSidebar, refreshCounts } = sidebar;
  const { push } = toasts;

  const collect = useCollect(
    useCallback(
      async (run) => {
        await Promise.all([refreshSidebar(), refreshAiStatus()]);
        if (run.articles_new > 0 || run.articles_evaluated > 0) setVersion((current) => current + 1);
      },
      [refreshSidebar, refreshAiStatus],
    ),
    pollIntervalMs,
  );

  // Search: input is applied to the hash URL after a short delay.
  const [searchText, setSearchText] = useState(route.page === "feed" || route.page === "discover" ? route.q : "");
  const debouncedSearch = useDebounced(searchText, searchDebounceMs);
  useEffect(() => {
    if (routePageRef.current !== "feed" && routePageRef.current !== "discover") return;
    // Intentionally depends only on the debounced input: external navigation must not reapply it.
    if (debouncedSearch.trim() !== route.q.trim()) navigate((current) => ({ ...current, q: debouncedSearch.trim() }), { replace: true });
  }, [debouncedSearch]);
  useEffect(() => {
    setSearchText(route.page === "feed" || route.page === "discover" ? route.q : "");
  }, [route.q, route.page]);

  // Changing view or filter closes the selected article.
  const activeKey = route.page === "discover" ? `discover:${discoverKey(route)}` : `feed:${feedKey(route)}`;
  useEffect(() => setSelectedId(null), [activeKey, route.page]);

  // Escape closes the mobile drawer or the mobile fullscreen reader overlay.
  useEffect(() => {
    if (!drawerOpen && selectedId === null) return;
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key !== "Escape") return;
      if (drawerOpen) {
        setDrawerOpen(false);
      } else if (selectedId !== null && window.matchMedia?.("(max-width: 860px)").matches) {
        setSelectedId(null);
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [drawerOpen, selectedId]);

  const isDiscover = route.page === "discover";
  const activeList = isDiscover ? discover : feed;
  const selected: ArticleOut | null = activeList.items.find((item) => item.id === selectedId) ?? null;
  const { detail, patchEvaluation } = useArticleDetail(selected?.id ?? null, version);

  // ------------------------------------------------------------ actions

  type ArticleLike = Pick<ArticleOut, "id" | "url" | "is_read" | "is_favorite">;
  type PatchFn = (id: number, patch: Partial<Pick<ArticleOut, "is_read" | "is_favorite">>) => void;

  const setItemRead = useCallback(
    async (article: ArticleLike, isRead: boolean, patch: PatchFn, refreshDiscoverCategories = false) => {
      patch(article.id, { is_read: isRead });
      try {
        await api.patchState(article.id, { is_read: isRead });
        void refreshCounts();
        if (refreshDiscoverCategories) setDiscoverCategoriesTick((current) => current + 1);
      } catch (error) {
        patch(article.id, { is_read: !isRead });
        push(errorMessage(error), "error");
      }
    },
    [refreshCounts, push],
  );

  const toggleItemFavorite = useCallback(
    async (article: ArticleLike, patch: PatchFn, refreshDiscoverCategories = false) => {
      const next = !article.is_favorite;
      patch(article.id, { is_favorite: next });
      try {
        await api.patchState(article.id, { is_favorite: next });
        void refreshCounts();
        if (refreshDiscoverCategories) setDiscoverCategoriesTick((current) => current + 1);
      } catch (error) {
        patch(article.id, { is_favorite: !next });
        push(errorMessage(error), "error");
      }
    },
    [refreshCounts, push],
  );

  /** Opens the original article in a new tab: this action marks it as read. */
  const openItemArticle = useCallback(
    (article: ArticleLike, patch: PatchFn, refreshDiscoverCategories = false) => {
      if (!isSafeUrl(article.url)) {
        push("This article's URL is not valid.", "error");
        return;
      }
      window.open(article.url, "_blank", "noopener,noreferrer");
      if (!article.is_read) void setItemRead(article, true, patch, refreshDiscoverCategories);
    },
    [setItemRead, push],
  );

  const shouldRefreshDiscoverCategories = isDiscover && (route.unread || route.favorites);
  const setRead = useCallback(
    (article: ArticleOut, isRead: boolean) => setItemRead(article, isRead, activeList.patchItem, shouldRefreshDiscoverCategories),
    [setItemRead, activeList.patchItem, shouldRefreshDiscoverCategories],
  );
  const toggleFavorite = useCallback(
    (article: ArticleOut) => toggleItemFavorite(article, activeList.patchItem, shouldRefreshDiscoverCategories),
    [toggleItemFavorite, activeList.patchItem, shouldRefreshDiscoverCategories],
  );
  const openArticle = useCallback(
    (article: ArticleOut) => openItemArticle(article, activeList.patchItem, shouldRefreshDiscoverCategories),
    [openItemArticle, activeList.patchItem, shouldRefreshDiscoverCategories],
  );

  const runEvaluationAction = useCallback(
    async (articleId: number, request: () => Promise<ArticleEvaluation>) => {
      setEvaluationBusy(true);
      try {
        const updated = await request();
        patchEvaluation(articleId, updated);
        setVersion((current) => current + 1);
        void refreshAiStatus();
      } catch (error) {
        push(errorMessage(error), "error");
      } finally {
        setEvaluationBusy(false);
      }
    },
    [patchEvaluation, refreshAiStatus, push],
  );

  const scope: { request: MarkReadRequest; description: string } = (() => {
    if (route.sourceId !== undefined) {
      const name = sidebar.sources.find((source) => source.id === route.sourceId)?.name ?? "this source";
      return { request: { source_id: route.sourceId }, description: `from "${name}"` };
    }
    if (route.folderId !== undefined) {
      const name = sidebar.folders.find((folder) => folder.id === route.folderId)?.name ?? "this folder";
      return { request: { folder_id: route.folderId }, description: `in folder "${name}"` };
    }
    return { request: { all: true }, description: "from ALL sources" };
  })();

  const hasContentFilters = Boolean(route.q.trim() || route.category || route.period || route.status || route.favorites);

  const markAllRead = useCallback(async () => {
    const suffix = hasContentFilters ? " (ignores active filters)" : "";
    if (!window.confirm(`Mark all articles ${scope.description} as read${suffix}?`)) return;
    try {
      const result = await api.markRead(scope.request);
      push(`${plural(result.updated, "article marked as read", "articles marked as read")}.`);
      setVersion((current) => current + 1);
      void refreshSidebar();
    } catch (error) {
      push(errorMessage(error), "error");
    }
  }, [hasContentFilters, scope.description, scope.request, push, refreshSidebar]);

  const clearFilters = useCallback(() => {
    setSearchText("");
    navigate((current) =>
      current.page === "discover"
        ? { ...DEFAULT_ROUTE, page: "discover" }
        : { ...DEFAULT_ROUTE, page: "feed", sourceId: current.sourceId, folderId: current.folderId },
    );
  }, [navigate]);

  const startRefresh = useCallback(() => void collect.start(undefined, { evaluate: true }), [collect.start]);
  const startCollectFor = useCallback((ids: number[]) => void collect.start(ids), [collect.start]);
  const startEvaluateOnly = useCallback(() => void collect.startEvaluate(), [collect.startEvaluate]);
  const cancelRun = useCallback(() => void collect.cancel(), [collect.cancel]);

  // ------------------------------------------------------------ keyboard shortcuts

  const index = activeList.items.findIndex((item) => item.id === selectedId);
  const select = (position: number) => {
    const item = activeList.items[position];
    if (item) setSelectedId(item.id);
  };
  useShortcuts(
    {
      j: () => (index + 1 < activeList.items.length ? select(index + 1) : void activeList.loadMore()),
      k: () => index > 0 && select(index - 1),
      m: () => selected && void setRead(selected, !selected.is_read),
      s: () => selected && void toggleFavorite(selected),
      o: () => selected && openArticle(selected),
      "/": () => searchRef.current?.focus(),
    },
    (route.page === "feed" || route.page === "discover") && !drawerOpen,
  );

  // ------------------------------------------------------------ rendering

  const title =
    route.sourceId !== undefined
      ? (sidebar.sources.find((source) => source.id === route.sourceId)?.name ?? "Source")
      : route.folderId !== undefined
        ? (sidebar.folders.find((folder) => folder.id === route.folderId)?.name ?? "Folder")
        : route.favorites
          ? "Favorites"
          : "All articles";

  const feedFiltered = Boolean(
    route.unread || route.favorites || route.period || route.category || route.status || route.q.trim() !== "",
  );
  const feedEmptyMessage = feedFiltered
    ? "No articles match these filters."
    : sidebar.loaded && sidebar.sources.length === 0
      ? 'No sources yet. Open "Manage sources" to add one.'
      : 'No articles yet. Click "Fetch articles" to collect from your sources.';

  const discoverFiltered = Boolean(
    route.unread || route.favorites || route.period || route.category || route.selectedOn || route.sourceId || route.q.trim() !== "",
  );
  const discoverEmptyMessage = discoverFiltered
    ? "No relevant articles match these filters."
    : 'No relevant articles yet. Click "Fetch articles" or "Evaluate" to analyze your recent articles.';

  const setDailyRead = useCallback(
    (item: DailyIssueItemOut, isRead: boolean) => setItemRead(item, isRead, daily.patchItem),
    [setItemRead, daily.patchItem],
  );
  const toggleDailyFavorite = useCallback(
    (item: DailyIssueItemOut) => toggleItemFavorite(item, daily.patchItem),
    [toggleItemFavorite, daily.patchItem],
  );
  const openDailyArticle = useCallback(
    (item: DailyIssueItemOut) => openItemArticle(item, daily.patchItem),
    [openItemArticle, daily.patchItem],
  );

  const handleGenerateDaily = useCallback(async () => {
    try {
      const result = await daily.generate();
      push(result.message);
      if (result.created && result.issue && routePageRef.current === "daily") {
        navigate((current) => ({ ...current, page: "daily", issueId: result.issue!.id }), { replace: true });
      }
    } catch (error) {
      push(errorMessage(error), "error");
    }
  }, [daily.generate, push, navigate]);

  const handleExportDaily = useCallback(async (issueId: number) => {
    try {
      const result = await daily.exportIssue(issueId);
      push(result.message, result.configured && !result.exported ? "error" : "info");
    } catch (error) {
      push(errorMessage(error), "error");
    }
  }, [daily.exportIssue, push]);

  const ollamaReady = Boolean(aiStatus?.ollama.reachable && aiStatus?.ollama.model_installed);
  const patchRoute = useCallback((patch: Partial<Route>) => navigate((current) => ({ ...current, ...patch })), [navigate]);

  const readerPane = (
    <section className="reader-pane" aria-label="Reader">
      <ArticleReader
        article={selected}
        detail={detail}
        categories={sidebar.categories}
        ollamaReady={ollamaReady}
        evaluationBusy={evaluationBusy}
        onOpen={() => selected && openArticle(selected)}
        onToggleRead={() => selected && void setRead(selected, !selected.is_read)}
        onToggleFavorite={() => selected && void toggleFavorite(selected)}
        onOverride={(patch) => selected && void runEvaluationAction(selected.id, () => api.putOverride(selected.id, patch))}
        onResetOverride={() => selected && void runEvaluationAction(selected.id, () => api.deleteOverride(selected.id))}
        onReevaluate={() => selected && void runEvaluationAction(selected.id, () => api.reevaluate(selected.id))}
        onBack={() => setSelectedId(null)}
      />
    </section>
  );

  return (
    <div className="app" data-reader={selected !== null}>
      <header className="topbar">
        <button
          type="button"
          className="menu"
          aria-label={drawerOpen ? "Close menu" : "Open menu"}
          aria-expanded={drawerOpen}
          onClick={() => setDrawerOpen(!drawerOpen)}
        >
          ☰
        </button>
        <span className="brand">
          <img className="brand-logo" src="/logo.png" alt="" width={28} height={28} />
          <span>DAILY</span>
        </span>
      </header>

      <Sidebar
        route={route}
        counts={sidebar.counts}
        folders={sidebar.folders}
        sources={sidebar.sources}
        collect={collect}
        aiStatus={aiStatus}
        open={drawerOpen}
        onRefresh={startRefresh}
        onEvaluate={startEvaluateOnly}
        onCancelRun={cancelRun}
        onNavigate={() => setDrawerOpen(false)}
      />
      {drawerOpen && <div className="scrim" aria-hidden="true" onClick={() => setDrawerOpen(false)} />}

      <main>
        {sidebar.error && (
          <div className="banner" role="alert">
            <span>{sidebar.error}</span>
            <button type="button" onClick={() => void refreshSidebar()}>Retry</button>
          </div>
        )}

        {route.page === "sources" && (
          <SourcesPage folders={sidebar.folders} sources={sidebar.sources} onChanged={refreshSidebar} notify={push} onCollect={startCollectFor} />
        )}
        {route.page === "settings" && (
          <SettingsPage
            theme={theme}
            onToggleTheme={toggleTheme}
            notify={push}
            onSaved={() => { void refreshAiStatus(); setVersion((c) => c + 1); }}
          />
        )}
        {route.page === "daily" && (
          <DailyPage
            issues={daily.issues}
            issue={daily.issue}
            status={daily.status}
            error={daily.error}
            generating={daily.generating}
            exporting={daily.exporting}
            onSelectIssue={(issueId) => navigate({ ...route, page: "daily", issueId })}
            onGenerate={() => void handleGenerateDaily()}
            onExport={(issueId) => void handleExportDaily(issueId)}
            onOpenArticle={openDailyArticle}
            onToggleRead={(item) => void setDailyRead(item, !item.is_read)}
            onToggleFavorite={(item) => void toggleDailyFavorite(item)}
            onRetry={daily.retry}
          />
        )}

        {route.page === "discover" && (
          <div className="feed">
            <section className="list-pane" aria-label="Relevant articles">
              {selected ? <h2 className="pane-title">DISCOVER</h2> : <h1 className="pane-title">DISCOVER</h1>}
              <DiscoverFilterBar
                route={route}
                sources={sidebar.sources}
                categories={discover.categories}
                days={discover.days}
                searchText={searchText}
                searchRef={searchRef}
                onSearchText={setSearchText}
                onChange={patchRoute}
                onClearFilters={clearFilters}
              />
              <ArticleList
                items={discover.items}
                selectedId={selectedId}
                status={discover.status}
                error={discover.error}
                hasMore={discover.nextCursor !== null}
                loadingMore={discover.loadingMore}
                moreError={discover.moreError}
                emptyMessage={discoverEmptyMessage}
                onSelect={setSelectedId}
                onLoadMore={() => void discover.loadMore()}
                onRetry={() => setVersion((current) => current + 1)}
              />
            </section>
            {readerPane}
          </div>
        )}

        {route.page === "feed" && (
          <div className="feed">
            <section className="list-pane" aria-label="Article list">
              {selected ? <h2 className="pane-title">{title}</h2> : <h1 className="pane-title">{title}</h1>}
              <FilterBar
                route={route}
                categories={sidebar.categories}
                searchText={searchText}
                searchRef={searchRef}
                markAllLabel="Mark all as read"
                onSearchText={setSearchText}
                onChange={patchRoute}
                onClearFilters={clearFilters}
                onMarkAllRead={() => void markAllRead()}
              />
              <ArticleList
                items={feed.items}
                selectedId={selectedId}
                status={feed.status}
                error={feed.error}
                hasMore={feed.nextCursor !== null}
                loadingMore={feed.loadingMore}
                moreError={feed.moreError}
                emptyMessage={feedEmptyMessage}
                onSelect={setSelectedId}
                onLoadMore={() => void feed.loadMore()}
                onRetry={() => setVersion((current) => current + 1)}
              />
            </section>
            {readerPane}
          </div>
        )}
      </main>

      <Toasts toasts={toasts.toasts} onDismiss={toasts.dismiss} />
    </div>
  );
}
