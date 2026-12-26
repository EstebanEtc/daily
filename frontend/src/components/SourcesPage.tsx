import { useCallback, useEffect, useState, type ChangeEvent, type FormEvent, type KeyboardEvent } from "react";
import { ApiError, api, opmlExportUrl } from "../api/client";
import type { FolderOut, PreviewOut, SourceOut, SourcePatch } from "../api/types";
import { errorMessage } from "../lib/errors";
import { formatRelative, isSafeUrl, plural } from "../lib/format";

type Notify = (message: string, kind?: "info" | "error") => void;

interface SourcesPageProps {
  folders: FolderOut[];
  sources: SourceOut[];
  onChanged: () => Promise<void> | void;
  notify: Notify;
  onCollect: (sourceIds: number[]) => void;
}

const LANGUAGE_PATTERN = /^[a-z]{2}(-[a-z]{2})?$/i;

/** ``null`` = no language, ``undefined`` = invalid input, otherwise lowercase language code. */
function normalizeLanguage(value: string): string | null | undefined {
  const trimmed = value.trim();
  if (!trimmed) return null;
  return LANGUAGE_PATTERN.test(trimmed) ? trimmed.toLowerCase() : undefined;
}

/** ID of the archived source reported by an "already exists" error (409), otherwise null. */
export function archivedSourceId(detail: unknown): number | null {
  if (!detail || typeof detail !== "object") return null;
  const { archived, existing_source_id: id } = detail as Record<string, unknown>;
  return archived === true && typeof id === "number" ? id : null;
}

function statusOf(source: SourceOut): string {
  if (source.archived_at) return "Archived";
  if (!source.is_active) return "Disabled";
  if (source.last_status === "error") return `Failed (${plural(source.consecutive_failures, "attempt", "attempts")})`;
  if (!source.last_fetched_at) return "Never fetched";
  return `OK · ${formatRelative(source.last_fetched_at)}`;
}

function commitOnEnter(event: KeyboardEvent<HTMLInputElement>) {
  if (event.key === "Enter") event.currentTarget.blur();
}

// ------------------------------------------------------------------ folders

function FolderRow({
  folder,
  busy,
  onRename,
  onDelete,
}: {
  folder: FolderOut;
  busy: boolean;
  onRename: (name: string) => Promise<boolean>;
  onDelete: () => void;
}) {
  const [name, setName] = useState(folder.name);
  useEffect(() => setName(folder.name), [folder.name]);

  const commit = () => {
    const trimmed = name.trim();
    if (!trimmed) {
      setName(folder.name);
    } else if (trimmed !== folder.name) {
      void onRename(trimmed).then((ok) => {
        if (!ok) setName(folder.name);
      });
    }
  };

  return (
    <li className="folder-row">
      <input
        value={name}
        aria-label={`Folder name ${folder.name}`}
        onChange={(event) => setName(event.target.value)}
        onBlur={commit}
        onKeyDown={commitOnEnter}
        maxLength={80}
      />
      <span className="muted">{plural(folder.source_count, "source")}</span>
      <button type="button" className="danger" disabled={busy} onClick={onDelete} aria-label={`Delete folder ${folder.name}`}>
        Delete
      </button>
    </li>
  );
}

function FoldersPanel({ folders, onChanged, notify }: Pick<SourcesPageProps, "folders" | "onChanged" | "notify">) {
  const [name, setName] = useState("");
  const [busy, setBusy] = useState(false);

  const run = async (action: () => Promise<unknown>, success: string): Promise<boolean> => {
    setBusy(true);
    let ok = false;
    try {
      await action();
      notify(success);
      ok = true;
    } catch (error) {
      notify(errorMessage(error), "error");
    } finally {
      setBusy(false);
    }
    await onChanged();
    return ok;
  };

  const create = async (event: FormEvent) => {
    event.preventDefault();
    const trimmed = name.trim();
    if (!trimmed || busy) return;
    const ok = await run(() => api.createFolder(trimmed), `Folder "${trimmed}" created.`);
    if (ok) setName("");
  };

  return (
    <section className="panel" aria-labelledby="folders-title">
      <h2 id="folders-title">Folders</h2>
      <form className="inline-form" onSubmit={(event) => void create(event)}>
        <input value={name} onChange={(event) => setName(event.target.value)} placeholder="New folder name" aria-label="New folder name" maxLength={80} />
        <button type="submit" disabled={busy || !name.trim()}>Create</button>
      </form>
      {folders.length === 0 ? (
        <p className="muted">No folders yet. Folders group your sources in the sidebar.</p>
      ) : (
        <ul className="folder-list">
          {folders.map((folder) => (
            <FolderRow
              key={folder.id}
              folder={folder}
              busy={busy}
              onRename={(newName) => run(() => api.patchFolder(folder.id, { name: newName }), `Folder renamed to "${newName}".`)}
              onDelete={() => {
                if (window.confirm(`Delete folder "${folder.name}"? Its sources and articles will be kept (unfiled).`)) {
                  void run(() => api.deleteFolder(folder.id), `Folder "${folder.name}" deleted.`);
                }
              }}
            />
          ))}
        </ul>
      )}
    </section>
  );
}

// ------------------------------------------------------------------ add a source

function AddSourcePanel({ folders, onChanged, notify, onCollect }: Omit<SourcesPageProps, "sources">) {
  const [url, setUrl] = useState("");
  const [preview, setPreview] = useState<PreviewOut | null>(null);
  const [name, setName] = useState("");
  const [language, setLanguage] = useState("");
  const [folderId, setFolderId] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [restorable, setRestorable] = useState<number | null>(null);

  const reset = () => {
    setUrl("");
    setPreview(null);
    setName("");
    setLanguage("");
    setFolderId("");
    setError(null);
    setRestorable(null);
  };

  const runPreview = async (event: FormEvent) => {
    event.preventDefault();
    const target = url.trim();
    if (!target) return;
    setBusy(true);
    setError(null);
    setPreview(null);
    setRestorable(null);
    try {
      const result = await api.previewSource(target);
      setPreview(result);
      setName(result.title ?? "");
      setLanguage(result.language ?? "");
    } catch (failure) {
      setError(errorMessage(failure));
    } finally {
      setBusy(false);
    }
  };

  const add = async () => {
    if (!preview) return;
    const parsedLanguage = normalizeLanguage(language);
    if (parsedLanguage === undefined) {
      setError("Language must be a two-letter code (for example en or fr).");
      return;
    }
    setBusy(true);
    setError(null);
    try {
      const source = await api.createSource({
        feed_url: preview.feed_url,
        name: name.trim(),
        language: parsedLanguage,
        folder_id: folderId ? Number(folderId) : null,
      });
      reset();
      await onChanged();
      notify(`${source.name} added: fetching articles…`);
      onCollect([source.id]);
    } catch (failure) {
      setError(errorMessage(failure));
      setRestorable(failure instanceof ApiError ? archivedSourceId(failure.detail) : null);
    } finally {
      setBusy(false);
    }
  };

  const restore = async (sourceId: number) => {
    setBusy(true);
    setError(null);
    try {
      await api.patchSource(sourceId, { archived: false });
      reset();
      await onChanged();
      notify("Source restored.");
    } catch (failure) {
      setError(errorMessage(failure));
    } finally {
      setBusy(false);
    }
  };

  return (
    <section className="panel" aria-labelledby="add-title">
      <h2 id="add-title">Add a source</h2>
      <form className="inline-form" onSubmit={runPreview}>
        <input
          type="url"
          value={url}
          onChange={(event) => setUrl(event.target.value)}
          placeholder="RSS feed or website URL"
          aria-label="Feed or website URL"
        />
        <button type="submit" disabled={busy || !url.trim()}>{busy && !preview ? "Checking…" : "Preview"}</button>
      </form>

      {error && (
        <p className="error" role="alert">
          {error}
          {restorable !== null && (
            <>
              {" "}
              <button type="button" disabled={busy} onClick={() => void restore(restorable)}>Restore archived source</button>
            </>
          )}
        </p>
      )}

      {preview && (
        <div className="preview" aria-label="Feed preview">
          {preview.discovered_from && <p className="muted">Feed auto-discovered from {preview.discovered_from}</p>}
          <p>
            <strong>{preview.title ?? "Untitled feed"}</strong> — {plural(preview.article_count, "article")}
            {preview.latest_published_at ? `, latest ${formatRelative(preview.latest_published_at)}` : ""}.
            {" "}Descriptions present for {preview.with_description}/{preview.article_count}.
          </p>
          <ul>
            {preview.sample.map((item, index) => (
              <li key={index}>{item.title}</li>
            ))}
          </ul>
          {preview.warning && <p className="muted">Warning: {preview.warning}</p>}

          {preview.existing_source_id !== null ? (
            preview.existing_source_archived ? (
              <p className="error" role="status">
                This source is archived.{" "}
                <button type="button" disabled={busy} onClick={() => void restore(preview.existing_source_id!)}>
                  Restore archived source
                </button>
              </p>
            ) : (
              <p className="error" role="status">This source is already in your list.</p>
            )
          ) : (
            <div className="add-fields">
              <label>
                Name
                <input value={name} onChange={(event) => setName(event.target.value)} maxLength={120} />
              </label>
              <label>
                Language
                <input value={language} onChange={(event) => setLanguage(event.target.value)} placeholder="en, fr…" maxLength={5} className="short" />
              </label>
              <label>
                Folder
                <select value={folderId} onChange={(event) => setFolderId(event.target.value)}>
                  <option value="">Unfiled</option>
                  {folders.map((folder) => (
                    <option key={folder.id} value={folder.id}>{folder.name}</option>
                  ))}
                </select>
              </label>
              <button type="button" className="primary" disabled={busy || !name.trim()} onClick={() => void add()}>
                Add this source
              </button>
              <button type="button" onClick={reset}>Cancel</button>
            </div>
          )}
        </div>
      )}
    </section>
  );
}

// ------------------------------------------------------------------ source list

interface RowProps {
  source: SourceOut;
  folders: FolderOut[];
  notify: Notify;
  onPatch: (source: SourceOut, patch: SourcePatch) => Promise<boolean>;
  onArchive: (source: SourceOut) => void;
}

function SourceRow({ source, folders, notify, onPatch, onArchive }: RowProps) {
  const [name, setName] = useState(source.name);
  const [language, setLanguage] = useState(source.language ?? "");
  useEffect(() => setName(source.name), [source.name]);
  useEffect(() => setLanguage(source.language ?? ""), [source.language]);

  const commitName = () => {
    const trimmed = name.trim();
    if (!trimmed) {
      setName(source.name);
    } else if (trimmed !== source.name) {
      void onPatch(source, { name: trimmed }).then((ok) => {
        if (!ok) setName(source.name);
      });
    }
  };
  const commitLanguage = () => {
    const parsed = normalizeLanguage(language);
    if (parsed === undefined) {
      notify("Language must be a two-letter code (for example en or fr).", "error");
      setLanguage(source.language ?? "");
    } else if (parsed !== source.language) {
      void onPatch(source, { language: parsed }).then((ok) => {
        if (!ok) setLanguage(source.language ?? "");
      });
    }
  };

  return (
    <tr className={source.is_active ? undefined : "inactive"}>
      <td>
        <input value={name} aria-label={`Name of ${source.name}`} onChange={(event) => setName(event.target.value)} onBlur={commitName} onKeyDown={commitOnEnter} maxLength={120} />
        {isSafeUrl(source.feed_url) ? (
          <a className="feed-url" href={source.feed_url} target="_blank" rel="noopener noreferrer" title="Feed URL">{source.feed_url}</a>
        ) : (
          <span className="feed-url" title="Feed URL">{source.feed_url}</span>
        )}
      </td>
      <td data-label="Language">
        <input value={language} className="short" aria-label={`Language of ${source.name}`} onChange={(event) => setLanguage(event.target.value)} onBlur={commitLanguage} onKeyDown={commitOnEnter} maxLength={5} />
      </td>
      <td data-label="Folder">
        <select
          value={source.folder_id ?? ""}
          aria-label={`Folder for ${source.name}`}
          onChange={(event) => onPatch(source, { folder_id: event.target.value ? Number(event.target.value) : null })}
        >
          <option value="">Unfiled</option>
          {folders.map((folder) => (
            <option key={folder.id} value={folder.id}>{folder.name}</option>
          ))}
        </select>
      </td>
      <td data-label="Active">
        <input type="checkbox" checked={source.is_active} aria-label={`Fetch ${source.name}`} onChange={(event) => onPatch(source, { is_active: event.target.checked })} />
      </td>
      <td data-label="Status" className={source.last_status === "error" ? "error" : undefined}>{statusOf(source)}</td>
      <td data-label="Articles" className="num">{source.article_count}</td>
      <td>
        <button type="button" className="danger" onClick={() => onArchive(source)} aria-label={`Archive ${source.name}`}>Archive</button>
      </td>
    </tr>
  );
}

function SourcesTable(props: Omit<RowProps, "source"> & { sources: SourceOut[] }) {
  const { sources, ...rest } = props;
  if (sources.length === 0) return <p className="muted">No sources yet. Add one above.</p>;
  return (
    <div className="table-wrap">
      <table>
        <thead>
          <tr>
            <th scope="col">Source</th>
            <th scope="col">Language</th>
            <th scope="col">Folder</th>
            <th scope="col">Active</th>
            <th scope="col">Status</th>
            <th scope="col">Articles</th>
            <th scope="col"><span className="sr-only">Actions</span></th>
          </tr>
        </thead>
        <tbody>
          {sources.map((source) => (
            <SourceRow key={source.id} source={source} {...rest} />
          ))}
        </tbody>
      </table>
    </div>
  );
}

function ArchivedSources({ refreshKey, onRestore, notify }: { refreshKey: number; onRestore: (source: SourceOut) => void; notify: Notify }) {
  const [open, setOpen] = useState(false);
  const [archived, setArchived] = useState<SourceOut[] | null>(null);
  const [loading, setLoading] = useState(false);

  useEffect(() => {
    if (!open) return;
    let cancelled = false;
    const controller = new AbortController();
    setLoading(true);
    api
      .sources(true, controller.signal)
      .then((all) => {
        if (cancelled || controller.signal.aborted) return;
        setArchived(all.filter((source) => source.archived_at));
      })
      .catch((error) => {
        if (cancelled || controller.signal.aborted) return;
        notify(errorMessage(error), "error");
      })
      .finally(() => {
        if (!cancelled && !controller.signal.aborted) setLoading(false);
      });
    return () => {
      cancelled = true;
      controller.abort();
    };
  }, [open, refreshKey, notify]);

  return (
    <section className="panel" aria-labelledby="archived-title">
      <h2 id="archived-title">Archived sources</h2>
      <button type="button" aria-expanded={open} onClick={() => setOpen(!open)}>
        {open ? "Hide archived sources" : "Show archived sources"}
      </button>
      {open && loading && !archived && <p className="muted" role="status">Loading…</p>}
      {open && archived && (
        archived.length === 0 ? (
          <p className="muted">No archived sources.</p>
        ) : (
          <ul className="archived-list">
            {archived.map((source) => (
              <li key={source.id}>
                <span>{source.name}</span>
                <span className="muted"> — {plural(source.article_count, "article kept", "articles kept")}</span>
                <button type="button" onClick={() => onRestore(source)} aria-label={`Restore ${source.name}`}>Restore</button>
              </li>
            ))}
          </ul>
        )
      )}
    </section>
  );
}

function OpmlPanel({ onChanged, notify }: Pick<SourcesPageProps, "onChanged" | "notify">) {
  const [busy, setBusy] = useState(false);

  const handleImport = async (event: ChangeEvent<HTMLInputElement>) => {
    const file = event.target.files?.[0];
    event.target.value = "";
    if (!file || busy) return;
    setBusy(true);
    try {
      const xml = await file.text();
      const { added, skipped, invalid, folders_created } = await api.importOpml(xml);
      notify(
        `OPML imported: ${added} added, ${skipped} skipped${invalid ? `, ${invalid} invalid` : ""}${folders_created ? `, ${folders_created} folder(s) created` : ""}.`,
      );
      await onChanged();
    } catch (error) {
      notify(errorMessage(error), "error");
    } finally {
      setBusy(false);
    }
  };

  return (
    <section className="panel" aria-labelledby="opml-title">
      <h2 id="opml-title">OPML import / export</h2>
      <p className="muted">Back up or migrate your subscriptions using standard OPML 2.0 files.</p>
      <div className="opml-actions">
        <a className="button-link" href={opmlExportUrl()} download="daily-sources.opml">Export OPML</a>
        <label className={`button-link opml-import${busy ? " disabled" : ""}`}>
          <span>{busy ? "Importing…" : "Import OPML…"}</span>
          <input
            type="file"
            className="sr-only"
            accept=".opml,.xml,text/xml,application/xml"
            aria-label="Import OPML file"
            disabled={busy}
            onChange={(event) => void handleImport(event)}
          />
        </label>
      </div>
    </section>
  );
}

export function SourcesPage({ folders, sources, onChanged, notify, onCollect }: SourcesPageProps) {
  const [archivedVersion, setArchivedVersion] = useState(0);

  const refresh = useCallback(async () => {
    await onChanged();
    setArchivedVersion((version) => version + 1);
  }, [onChanged]);

  const patchSource = useCallback(
    async (source: SourceOut, patch: SourcePatch): Promise<boolean> => {
      let ok = false;
      try {
        await api.patchSource(source.id, patch);
        ok = true;
      } catch (error) {
        notify(errorMessage(error), "error");
      }
      await refresh();  // on error, also resets the display to the actual state
      return ok;
    },
    [notify, refresh],
  );

  const archive = useCallback(
    async (source: SourceOut) => {
      if (!window.confirm(`Archive "${source.name}"? It will no longer be fetched, but its ${plural(source.article_count, "article")} will remain in FEED.`)) return;
      try {
        await api.archiveSource(source.id);
        notify(`Source "${source.name}" archived.`);
      } catch (error) {
        notify(errorMessage(error), "error");
      }
      await refresh();
    },
    [notify, refresh],
  );

  const restore = useCallback(
    (source: SourceOut) => void patchSource(source, { archived: false }),
    [patchSource],
  );

  return (
    <div className="page sources-page">
      <h1>Manage sources</h1>
      <AddSourcePanel folders={folders} onChanged={refresh} notify={notify} onCollect={onCollect} />
      <FoldersPanel folders={folders} onChanged={refresh} notify={notify} />
      <section className="panel" aria-labelledby="sources-title">
        <h2 id="sources-title">Sources ({sources.length})</h2>
        <SourcesTable sources={sources} folders={folders} notify={notify} onPatch={patchSource} onArchive={(source) => void archive(source)} />
      </section>
      <ArchivedSources refreshKey={archivedVersion} onRestore={restore} notify={notify} />
      <OpmlPanel onChanged={refresh} notify={notify} />
    </div>
  );
}
