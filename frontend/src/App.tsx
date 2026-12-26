import { useCallback, useEffect, useRef, useState } from "react";
import { api } from "./api/client";
import type { ArticleOut, DailyIssueItemOut, MarkReadRequest } from "./api/types";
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
import { discoverKey, feedKey, type Route } from "./lib/route";

interface AppProps {
  /** Intervalle de suivi d'une collecte, en ms (réduit dans les tests). */
  pollIntervalMs?: number;
  /** Délai avant d'appliquer la saisie de recherche, en ms (réduit dans les tests). */
  searchDebounceMs?: number;
}

export default function App({ pollIntervalMs = 1000, searchDebounceMs = 300 }: AppProps) {
  const [route, navigate] = useHashRoute();
  const sidebar = useSidebarData();
  const { theme, toggleTheme } = useTheme();
  const { aiStatus, refresh: refreshAiStatus } = useAiStatus();
  const toasts = useToasts();
  const [version, setVersion] = useState(0);
  const feed = useFeed(route, version);
  const discover = useDiscover(route, version);
  const daily = useDaily(route.page === "daily", route.issueId);
  const [selectedId, setSelectedId] = useState<number | null>(null);
  const [drawerOpen, setDrawerOpen] = useState(false);
  const [evaluationBusy, setEvaluationBusy] = useState(false);
  const searchRef = useRef<HTMLInputElement | null>(null);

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

  // Recherche : la saisie est appliquée à l'adresse après un court délai.
  const [searchText, setSearchText] = useState(route.q);
  const debouncedSearch = useDebounced(searchText, searchDebounceMs);
  useEffect(() => {
    // Ne dépend volontairement que de la saisie retardée : une navigation externe ne doit pas la réappliquer.
    if (debouncedSearch.trim() !== route.q.trim()) navigate((current) => ({ ...current, q: debouncedSearch.trim() }), { replace: true });
  }, [debouncedSearch]);
  useEffect(() => setSearchText(route.q), [route.q]);

  // Changer d'espace ou de filtre referme l'article sélectionné.
  const activeKey = route.page === "discover" ? `discover:${discoverKey(route)}` : `feed:${feedKey(route)}`;
  useEffect(() => setSelectedId(null), [activeKey, route.page]);

  const isDiscover = route.page === "discover";
  const activeList = isDiscover ? discover : feed;
  const selected: ArticleOut | null = activeList.items.find((item) => item.id === selectedId) ?? null;
  const { detail, patchEvaluation } = useArticleDetail(selected?.id ?? null);

  // ------------------------------------------------------------ actions

  const setRead = useCallback(
    async (article: ArticleOut, isRead: boolean) => {
      activeList.patchItem(article.id, { is_read: isRead });
      try {
        await api.patchState(article.id, { is_read: isRead });
        void refreshCounts();
      } catch (error) {
        activeList.patchItem(article.id, { is_read: !isRead });
        push(errorMessage(error), "error");
      }
    },
    [activeList.patchItem, refreshCounts, push],
  );

  const toggleFavorite = useCallback(
    async (article: ArticleOut) => {
      const next = !article.is_favorite;
      activeList.patchItem(article.id, { is_favorite: next });
      try {
        await api.patchState(article.id, { is_favorite: next });
        void refreshCounts();
      } catch (error) {
        activeList.patchItem(article.id, { is_favorite: !next });
        push(errorMessage(error), "error");
      }
    },
    [activeList.patchItem, refreshCounts, push],
  );

  /** Ouvre l'article d'origine dans un nouvel onglet : c'est ce geste qui le marque comme lu. */
  const openArticle = useCallback(
    (article: ArticleOut) => {
      if (!isSafeUrl(article.url)) {
        push("L'adresse de cet article n'est pas valide.", "error");
        return;
      }
      window.open(article.url, "_blank", "noopener,noreferrer");
      if (!article.is_read) void setRead(article, true);
    },
    [setRead, push],
  );

  const runEvaluationAction = useCallback(
    async (articleId: number, request: () => Promise<ReturnType<typeof api.putOverride> extends Promise<infer R> ? R : never>) => {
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
      const name = sidebar.sources.find((source) => source.id === route.sourceId)?.name ?? "cette source";
      return { request: { source_id: route.sourceId }, description: `de « ${name} »` };
    }
    if (route.folderId !== undefined) {
      const name = sidebar.folders.find((folder) => folder.id === route.folderId)?.name ?? "ce dossier";
      return { request: { folder_id: route.folderId }, description: `du dossier « ${name} »` };
    }
    return { request: { all: true }, description: "de TOUTES les sources" };
  })();

  const markAllRead = useCallback(async () => {
    if (!window.confirm(`Marquer comme lus tous les articles ${scope.description} ?`)) return;
    try {
      const result = await api.markRead(scope.request);
      push(`${plural(result.updated, "article marqué comme lu", "articles marqués comme lus")}.`);
      setVersion((current) => current + 1);
      void refreshSidebar();
    } catch (error) {
      push(errorMessage(error), "error");
    }
  }, [scope.description, scope.request, push, refreshSidebar]);

  const startRefresh = useCallback(() => void collect.start(undefined, { evaluate: true }), [collect.start]);
  const startCollectFor = useCallback((ids: number[]) => void collect.start(ids), [collect.start]);
  const startEvaluateOnly = useCallback(() => void collect.startEvaluate(), [collect.startEvaluate]);
  const cancelRun = useCallback(() => void collect.cancel(), [collect.cancel]);

  // ------------------------------------------------------------ raccourcis clavier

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
    route.page === "feed" || route.page === "discover",
  );

  // ------------------------------------------------------------ affichage

  const title =
    route.sourceId !== undefined
      ? (sidebar.sources.find((source) => source.id === route.sourceId)?.name ?? "Source")
      : route.folderId !== undefined
        ? (sidebar.folders.find((folder) => folder.id === route.folderId)?.name ?? "Dossier")
        : route.favorites
          ? "Favoris"
          : "Tous les articles";

  const feedFiltered = Boolean(
    route.unread || route.favorites || route.period || route.category || route.status || route.q.trim() !== "",
  );
  const feedEmptyMessage = feedFiltered
    ? "Aucun article ne correspond à ces filtres."
    : sidebar.sources.length === 0
      ? "Aucune source pour l'instant. Ouvrez « Gérer les sources » pour en ajouter une."
      : "Aucun article pour l'instant. Cliquez sur « Recherche d'articles » pour collecter vos sources.";

  const discoverFiltered = Boolean(
    route.unread || route.favorites || route.period || route.category || route.selectedOn || route.sourceId || route.q.trim() !== "",
  );
  const discoverEmptyMessage = discoverFiltered
    ? "Aucun article pertinent ne correspond à ces filtres."
    : "Aucun article pertinent pour l'instant. Cliquez sur « Recherche d'articles » ou « Évaluer » pour analyser vos articles récents.";

  const setDailyRead = useCallback(
    async (item: DailyIssueItemOut, isRead: boolean) => {
      daily.patchItem(item.id, { is_read: isRead });
      try {
        await api.patchState(item.id, { is_read: isRead });
        void refreshCounts();
      } catch (error) {
        daily.patchItem(item.id, { is_read: !isRead });
        push(errorMessage(error), "error");
      }
    },
    [daily.patchItem, refreshCounts, push],
  );

  const toggleDailyFavorite = useCallback(
    async (item: DailyIssueItemOut) => {
      const next = !item.is_favorite;
      daily.patchItem(item.id, { is_favorite: next });
      try {
        await api.patchState(item.id, { is_favorite: next });
        void refreshCounts();
      } catch (error) {
        daily.patchItem(item.id, { is_favorite: !next });
        push(errorMessage(error), "error");
      }
    },
    [daily.patchItem, refreshCounts, push],
  );

  const openDailyArticle = useCallback(
    (item: DailyIssueItemOut) => {
      if (!isSafeUrl(item.url)) {
        push("L'adresse de cet article n'est pas valide.", "error");
        return;
      }
      window.open(item.url, "_blank", "noopener,noreferrer");
      if (!item.is_read) void setDailyRead(item, true);
    },
    [setDailyRead, push],
  );

  const handleGenerateDaily = useCallback(async () => {
    try {
      const result = await daily.generate();
      push(result.message);
      if (result.created && result.issue) {
        navigate({ ...route, page: "daily", issueId: result.issue.id }, { replace: true });
      }
    } catch (error) {
      push(errorMessage(error), "error");
    }
  }, [daily.generate, push, navigate, route]);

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
    <section className="reader-pane" aria-label="Lecture">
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
        <button type="button" className="menu" aria-label="Ouvrir le menu" aria-expanded={drawerOpen} onClick={() => setDrawerOpen(!drawerOpen)}>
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
            <button type="button" onClick={() => void refreshSidebar()}>Réessayer</button>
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
            onSelectIssue={(issueId) => navigate({ ...route, page: "daily", issueId })}
            onGenerate={() => void handleGenerateDaily()}
            onExport={(issueId) => void handleExportDaily(issueId)}
            onOpenArticle={openDailyArticle}
            onToggleRead={(item) => void setDailyRead(item, !item.is_read)}
            onToggleFavorite={(item) => void toggleDailyFavorite(item)}
            onRetry={() => navigate({ ...route, page: "daily" })}
          />
        )}

        {route.page === "discover" && (
          <div className="feed">
            <section className="list-pane" aria-label="Articles pertinents">
              <h1 className="pane-title">DISCOVER</h1>
              <DiscoverFilterBar
                route={route}
                sources={sidebar.sources}
                categories={discover.categories}
                days={discover.days}
                searchText={searchText}
                searchRef={searchRef}
                onSearchText={setSearchText}
                onChange={patchRoute}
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
            <section className="list-pane" aria-label="Liste des articles">
              <h1 className="pane-title">{title}</h1>
              <FilterBar
                route={route}
                categories={sidebar.categories}
                searchText={searchText}
                searchRef={searchRef}
                markAllLabel="Tout marquer comme lu"
                onSearchText={setSearchText}
                onChange={patchRoute}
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
