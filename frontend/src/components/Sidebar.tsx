import type { AiStatus, Counts, FolderOut, SourceOut } from "../api/types";
import type { CollectState } from "../hooks/useCollect";
import { DEFAULT_ROUTE, toHash, type Route } from "../lib/route";

interface SidebarProps {
  route: Route;
  counts: Counts | null;
  folders: FolderOut[];
  sources: SourceOut[];
  collect: CollectState;
  aiStatus: AiStatus | null;
  open: boolean;
  onRefresh: () => void;
  onEvaluate: () => void;
  onCancelRun: () => void;
  onNavigate: () => void;
}

function Badge({ count }: { count: number | undefined }) {
  return count ? (
    <span className="badge">
      <span aria-hidden="true">{count}</span>
      <span className="sr-only">{count} unread</span>
    </span>
  ) : null;
}

function runLabel(collect: CollectState): string {
  if (collect.phase !== "running") return "Fetch articles";
  const run = collect.run;
  if (run?.stage === "evaluate") {
    return run.articles_to_evaluate > 0
      ? `Evaluating… ${run.articles_evaluated}/${run.articles_to_evaluate}`
      : "Evaluating…";
  }
  const progress = run && run.feeds_total > 0 ? ` ${run.feeds_done}/${run.feeds_total}` : "";
  return `Fetching…${progress}`;
}

export function Sidebar({
  route, counts, folders, sources, collect, aiStatus, open, onRefresh, onEvaluate, onCancelRun, onNavigate,
}: SidebarProps) {
  const onFeed = route.page === "feed";
  const onDiscover = route.page === "discover";
  const noScope = onFeed && route.sourceId === undefined && route.folderId === undefined;
  const hasNarrowerFeedLink = onFeed && (noScope || route.folderId !== undefined || route.sourceId !== undefined);
  const running = collect.phase === "running";

  const unfiled = sources.filter((source) => source.folder_id === null);
  const sourceLink = (source: SourceOut) => (
    <li key={source.id}>
      <a
        href={toHash({ ...DEFAULT_ROUTE, sourceId: source.id })}
        aria-current={onFeed && route.sourceId === source.id ? "page" : undefined}
        className={source.is_active ? undefined : "muted"}
        onClick={onNavigate}
      >
        <span className="label">{source.name}</span>
        {source.last_status === "error" && (
          <span className="warn" role="img" title="The last fetch for this source failed" aria-label="failed">⚠</span>
        )}
        <Badge count={counts?.sources[String(source.id)]} />
      </a>
    </li>
  );

  return (
    <aside className="sidebar" data-open={open} aria-label="Navigation">
      <div className="sidebar-header">
        <div className="brand">
          <img className="brand-logo" src="/logo.png" alt="" width={44} height={44} />
          <span>DAILY</span>
        </div>
        <button type="button" className="sidebar-close" aria-label="Close menu" onClick={onNavigate}>
          ×
        </button>
      </div>

      <div className="refresh-row">
        <button type="button" className="refresh" onClick={onRefresh} disabled={running}>
          {runLabel(collect)}
        </button>
        {running && collect.run && (
          <button type="button" className="cancel-run" onClick={onCancelRun} aria-label="Cancel current run">
            Cancel
          </button>
        )}
      </div>
      <p className="collect-status" role="status" aria-live="polite">
        {collect.phase === "done" || collect.phase === "error" ? collect.message : ""}
      </p>

      {aiStatus && (
        <div className="ai-status">
          {!aiStatus.ollama.reachable ? (
            <span className="warn" title={aiStatus.ollama.error ?? undefined}>AI: Ollama offline</span>
          ) : !aiStatus.ollama.model_installed ? (
            <span className="warn" title={aiStatus.ollama.error ?? undefined}>AI: missing model</span>
          ) : aiStatus.pending > 0 ? (
            <>
              <span>AI: {aiStatus.pending} to evaluate</span>
              {!running && (
                <button type="button" className="link-button" onClick={onEvaluate}>
                  Evaluate
                </button>
              )}
            </>
          ) : (
            <span className="muted">AI ready ({aiStatus.ollama.model})</span>
          )}
        </div>
      )}

      <nav aria-label="Sections">
        <ul className="nav">
          <li>
            <a href={toHash(DEFAULT_ROUTE)} aria-current={onFeed && !hasNarrowerFeedLink ? "page" : undefined} onClick={onNavigate}>
              <span className="label">FEED</span>
              <Badge count={counts?.total_unread} />
            </a>
          </li>
          <li>
            <a href="#/discover" aria-current={onDiscover ? "page" : undefined} onClick={onNavigate}>
              <span className="label">DISCOVER</span>
            </a>
          </li>
          <li>
            <a href="#/daily" aria-current={route.page === "daily" ? "page" : undefined} onClick={onNavigate}>
              <span className="label">DAILY</span>
            </a>
          </li>
        </ul>
      </nav>

      <nav aria-label="Sources" className="tree">
        <ul>
          <li>
            <a
              href={toHash(DEFAULT_ROUTE)}
              aria-current={noScope && !route.favorites ? "page" : undefined}
              onClick={onNavigate}
            >
              <span className="label">All articles</span>
            </a>
          </li>
          <li>
            <a
              href={toHash({ ...DEFAULT_ROUTE, favorites: true })}
              aria-current={noScope && route.favorites ? "page" : undefined}
              onClick={onNavigate}
            >
              <span className="label">Favorites</span>
              {counts && counts.favorites > 0 && <span className="count">{counts.favorites}</span>}
            </a>
          </li>
        </ul>

        {folders.map((folder) => {
          const inFolder = sources.filter((source) => source.folder_id === folder.id);
          return (
            <section key={folder.id} aria-label={`Folder ${folder.name}`}>
              <a
                className="folder"
                href={toHash({ ...DEFAULT_ROUTE, folderId: folder.id })}
                aria-current={onFeed && route.folderId === folder.id && route.sourceId === undefined ? "page" : undefined}
                onClick={onNavigate}
              >
                <span className="label">{folder.name}</span>
                <Badge count={counts?.folders[String(folder.id)]} />
              </a>
              <ul>{inFolder.map(sourceLink)}</ul>
            </section>
          );
        })}

        {unfiled.length > 0 && (
          <section aria-label="Unfiled sources">
            {folders.length > 0 && <h2 className="folder-title">Unfiled</h2>}
            <ul>{unfiled.map(sourceLink)}</ul>
          </section>
        )}
      </nav>

      <div className="sidebar-footer">
        <a className="manage" href="#/sources" aria-current={route.page === "sources" ? "page" : undefined} onClick={onNavigate}>
          Manage sources
        </a>
        <a href="#/settings" aria-current={route.page === "settings" ? "page" : undefined} onClick={onNavigate}>
          Settings
        </a>
      </div>
    </aside>
  );
}
