import { useCallback, useEffect, useState, type FormEvent, type KeyboardEvent } from "react";
import { ApiError, api } from "../api/client";
import type { FolderOut, PreviewOut, SourceOut, SourcePatch } from "../api/types";
import { errorMessage } from "../lib/errors";
import { formatRelative, plural } from "../lib/format";

type Notify = (message: string, kind?: "info" | "error") => void;

interface SourcesPageProps {
  folders: FolderOut[];
  sources: SourceOut[];
  onChanged: () => Promise<void> | void;
  notify: Notify;
  onCollect: (sourceIds: number[]) => void;
}

const LANGUAGE_PATTERN = /^[a-z]{2}(-[a-z]{2})?$/i;

/** ``null`` = pas de langue, ``undefined`` = saisie invalide, sinon la langue en minuscules. */
function normalizeLanguage(value: string): string | null | undefined {
  const trimmed = value.trim();
  if (!trimmed) return null;
  return LANGUAGE_PATTERN.test(trimmed) ? trimmed.toLowerCase() : undefined;
}

/** Identifiant de la source archivée signalée par une erreur « existe déjà » (409), sinon null. */
export function archivedSourceId(detail: unknown): number | null {
  if (!detail || typeof detail !== "object") return null;
  const { archived, existing_source_id: id } = detail as Record<string, unknown>;
  return archived === true && typeof id === "number" ? id : null;
}

function statusOf(source: SourceOut): string {
  if (source.archived_at) return "Archivée";
  if (!source.is_active) return "Désactivée";
  if (source.last_status === "error") return `En échec (${plural(source.consecutive_failures, "tentative", "tentatives")})`;
  if (!source.last_fetched_at) return "Jamais collectée";
  return `OK · ${formatRelative(source.last_fetched_at)}`;
}

function commitOnEnter(event: KeyboardEvent<HTMLInputElement>) {
  if (event.key === "Enter") event.currentTarget.blur();
}

// ------------------------------------------------------------------ dossiers

function FolderRow({ folder, onRename, onDelete }: { folder: FolderOut; onRename: (name: string) => void; onDelete: () => void }) {
  const [name, setName] = useState(folder.name);
  useEffect(() => setName(folder.name), [folder.name]);

  const commit = () => {
    const trimmed = name.trim();
    if (!trimmed) setName(folder.name);
    else if (trimmed !== folder.name) onRename(trimmed);
  };

  return (
    <li className="folder-row">
      <input
        value={name}
        aria-label={`Nom du dossier ${folder.name}`}
        onChange={(event) => setName(event.target.value)}
        onBlur={commit}
        onKeyDown={commitOnEnter}
        maxLength={80}
      />
      <span className="muted">{plural(folder.source_count, "source")}</span>
      <button type="button" className="danger" onClick={onDelete} aria-label={`Supprimer le dossier ${folder.name}`}>
        Supprimer
      </button>
    </li>
  );
}

function FoldersPanel({ folders, onChanged, notify }: Pick<SourcesPageProps, "folders" | "onChanged" | "notify">) {
  const [name, setName] = useState("");

  const run = async (action: () => Promise<unknown>, success: string) => {
    try {
      await action();
      notify(success);
    } catch (error) {
      notify(errorMessage(error), "error");
    }
    await onChanged();
  };

  const create = (event: FormEvent) => {
    event.preventDefault();
    const trimmed = name.trim();
    if (!trimmed) return;
    setName("");
    void run(() => api.createFolder(trimmed), `Dossier « ${trimmed} » créé.`);
  };

  return (
    <section className="panel" aria-labelledby="folders-title">
      <h2 id="folders-title">Dossiers</h2>
      <form className="inline-form" onSubmit={create}>
        <input value={name} onChange={(event) => setName(event.target.value)} placeholder="Nouveau dossier" aria-label="Nom du nouveau dossier" maxLength={80} />
        <button type="submit" disabled={!name.trim()}>Créer</button>
      </form>
      {folders.length === 0 ? (
        <p className="muted">Aucun dossier. Les dossiers regroupent vos sources dans la barre latérale.</p>
      ) : (
        <ul className="folder-list">
          {folders.map((folder) => (
            <FolderRow
              key={folder.id}
              folder={folder}
              onRename={(newName) => void run(() => api.patchFolder(folder.id, { name: newName }), `Dossier renommé en « ${newName} ».`)}
              onDelete={() => {
                if (window.confirm(`Supprimer le dossier « ${folder.name} » ? Ses sources et leurs articles sont conservés (sans dossier).`)) {
                  void run(() => api.deleteFolder(folder.id), `Dossier « ${folder.name} » supprimé.`);
                }
              }}
            />
          ))}
        </ul>
      )}
    </section>
  );
}

// ------------------------------------------------------------------ ajout d'une source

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
      setError("La langue doit être un code de deux lettres (par exemple fr ou en).");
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
      notify(`Source « ${source.name} » ajoutée : collecte en cours…`);
      onCollect([source.id]);
    } catch (failure) {
      setError(errorMessage(failure));
      setRestorable(failure instanceof ApiError ? archivedSourceId(failure.detail) : null);
    } finally {
      setBusy(false);
    }
  };

  const restore = async () => {
    if (restorable === null) return;
    try {
      await api.patchSource(restorable, { archived: false });
      reset();
      await onChanged();
      notify("Source restaurée.");
    } catch (failure) {
      setError(errorMessage(failure));
    }
  };

  return (
    <section className="panel" aria-labelledby="add-title">
      <h2 id="add-title">Ajouter une source</h2>
      <form className="inline-form" onSubmit={runPreview}>
        <input
          type="url"
          value={url}
          onChange={(event) => setUrl(event.target.value)}
          placeholder="Adresse d'un flux RSS ou d'un site"
          aria-label="Adresse du flux ou du site"
        />
        <button type="submit" disabled={busy || !url.trim()}>{busy && !preview ? "Analyse…" : "Aperçu"}</button>
      </form>

      {error && (
        <p className="error" role="alert">
          {error}
          {restorable !== null && (
            <>
              {" "}
              <button type="button" onClick={() => void restore()}>Restaurer la source archivée</button>
            </>
          )}
        </p>
      )}

      {preview && (
        <div className="preview" aria-label="Aperçu du flux">
          {preview.discovered_from && <p className="muted">Flux trouvé automatiquement à partir de {preview.discovered_from}</p>}
          <p>
            <strong>{preview.title ?? "Flux sans titre"}</strong> — {plural(preview.article_count, "article")}
            {preview.latest_published_at ? `, dernier ${formatRelative(preview.latest_published_at)}` : ""}.
            {" "}Description présente pour {preview.with_description}/{preview.article_count}.
          </p>
          <ul>
            {preview.sample.map((item, index) => (
              <li key={index}>{item.title}</li>
            ))}
          </ul>
          {preview.warning && <p className="muted">Avertissement : {preview.warning}</p>}

          {preview.existing_source_id !== null ? (
            <p className="error" role="status">Cette source figure déjà dans votre liste (ou parmi les sources archivées).</p>
          ) : (
            <div className="add-fields">
              <label>
                Nom
                <input value={name} onChange={(event) => setName(event.target.value)} maxLength={120} />
              </label>
              <label>
                Langue
                <input value={language} onChange={(event) => setLanguage(event.target.value)} placeholder="fr, en…" maxLength={5} className="short" />
              </label>
              <label>
                Dossier
                <select value={folderId} onChange={(event) => setFolderId(event.target.value)}>
                  <option value="">Sans dossier</option>
                  {folders.map((folder) => (
                    <option key={folder.id} value={folder.id}>{folder.name}</option>
                  ))}
                </select>
              </label>
              <button type="button" className="primary" disabled={busy || !name.trim()} onClick={() => void add()}>
                Ajouter cette source
              </button>
              <button type="button" onClick={reset}>Annuler</button>
            </div>
          )}
        </div>
      )}
    </section>
  );
}

// ------------------------------------------------------------------ liste des sources

interface RowProps {
  source: SourceOut;
  folders: FolderOut[];
  notify: Notify;
  onPatch: (source: SourceOut, patch: SourcePatch) => void;
  onArchive: (source: SourceOut) => void;
}

function SourceRow({ source, folders, notify, onPatch, onArchive }: RowProps) {
  const [name, setName] = useState(source.name);
  const [language, setLanguage] = useState(source.language ?? "");
  useEffect(() => setName(source.name), [source.name]);
  useEffect(() => setLanguage(source.language ?? ""), [source.language]);

  const commitName = () => {
    const trimmed = name.trim();
    if (!trimmed) setName(source.name);
    else if (trimmed !== source.name) onPatch(source, { name: trimmed });
  };
  const commitLanguage = () => {
    const parsed = normalizeLanguage(language);
    if (parsed === undefined) {
      notify("La langue doit être un code de deux lettres (par exemple fr ou en).", "error");
      setLanguage(source.language ?? "");
    } else if (parsed !== source.language) {
      onPatch(source, { language: parsed });
    }
  };

  return (
    <tr className={source.is_active ? undefined : "inactive"}>
      <td>
        <input value={name} aria-label={`Nom de ${source.name}`} onChange={(event) => setName(event.target.value)} onBlur={commitName} onKeyDown={commitOnEnter} maxLength={120} />
        <a className="feed-url" href={source.feed_url} target="_blank" rel="noopener noreferrer" title="Adresse du flux">{source.feed_url}</a>
      </td>
      <td data-label="Langue">
        <input value={language} className="short" aria-label={`Langue de ${source.name}`} onChange={(event) => setLanguage(event.target.value)} onBlur={commitLanguage} onKeyDown={commitOnEnter} maxLength={5} />
      </td>
      <td data-label="Dossier">
        <select
          value={source.folder_id ?? ""}
          aria-label={`Dossier de ${source.name}`}
          onChange={(event) => onPatch(source, { folder_id: event.target.value ? Number(event.target.value) : null })}
        >
          <option value="">Sans dossier</option>
          {folders.map((folder) => (
            <option key={folder.id} value={folder.id}>{folder.name}</option>
          ))}
        </select>
      </td>
      <td data-label="Active">
        <input type="checkbox" checked={source.is_active} aria-label={`Collecter ${source.name}`} onChange={(event) => onPatch(source, { is_active: event.target.checked })} />
      </td>
      <td data-label="État" className={source.last_status === "error" ? "error" : undefined}>{statusOf(source)}</td>
      <td data-label="Articles" className="num">{source.article_count}</td>
      <td>
        <button type="button" className="danger" onClick={() => onArchive(source)} aria-label={`Archiver ${source.name}`}>Archiver</button>
      </td>
    </tr>
  );
}

function SourcesTable(props: Omit<RowProps, "source"> & { sources: SourceOut[] }) {
  const { sources, ...rest } = props;
  if (sources.length === 0) return <p className="muted">Aucune source. Ajoutez-en une ci-dessus.</p>;
  return (
    <div className="table-wrap">
      <table>
        <thead>
          <tr>
            <th scope="col">Source</th>
            <th scope="col">Langue</th>
            <th scope="col">Dossier</th>
            <th scope="col">Active</th>
            <th scope="col">État</th>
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

  useEffect(() => {
    if (!open) return;
    api
      .sources(true)
      .then((all) => setArchived(all.filter((source) => source.archived_at)))
      .catch((error) => notify(errorMessage(error), "error"));
  }, [open, refreshKey, notify]);

  return (
    <section className="panel" aria-labelledby="archived-title">
      <h2 id="archived-title">Sources archivées</h2>
      <button type="button" aria-expanded={open} onClick={() => setOpen(!open)}>
        {open ? "Masquer les sources archivées" : "Afficher les sources archivées"}
      </button>
      {open && archived && (
        archived.length === 0 ? (
          <p className="muted">Aucune source archivée.</p>
        ) : (
          <ul className="archived-list">
            {archived.map((source) => (
              <li key={source.id}>
                <span>{source.name}</span>
                <span className="muted"> — {plural(source.article_count, "article conservé", "articles conservés")}</span>
                <button type="button" onClick={() => onRestore(source)} aria-label={`Restaurer ${source.name}`}>Restaurer</button>
              </li>
            ))}
          </ul>
        )
      )}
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
    async (source: SourceOut, patch: SourcePatch) => {
      try {
        await api.patchSource(source.id, patch);
      } catch (error) {
        notify(errorMessage(error), "error");
      }
      await refresh();  // en cas d'erreur, remet aussi l'affichage dans l'état réel
    },
    [notify, refresh],
  );

  const archive = useCallback(
    async (source: SourceOut) => {
      if (!window.confirm(`Archiver « ${source.name} » ? Elle ne sera plus collectée, mais ses ${plural(source.article_count, "article")} restent dans FEED.`)) return;
      try {
        await api.archiveSource(source.id);
        notify(`Source « ${source.name} » archivée.`);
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
      <h1>Gérer les sources</h1>
      <AddSourcePanel folders={folders} onChanged={refresh} notify={notify} onCollect={onCollect} />
      <FoldersPanel folders={folders} onChanged={refresh} notify={notify} />
      <section className="panel" aria-labelledby="sources-title">
        <h2 id="sources-title">Sources ({sources.length})</h2>
        <SourcesTable sources={sources} folders={folders} notify={notify} onPatch={(source, patch) => void patchSource(source, patch)} onArchive={(source) => void archive(source)} />
      </section>
      <ArchivedSources refreshKey={archivedVersion} onRestore={restore} notify={notify} />
    </div>
  );
}
