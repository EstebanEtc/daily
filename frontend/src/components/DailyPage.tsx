import { dailyHtmlUrl } from "../api/client";
import type { DailyIssueDetail, DailyIssueItemOut, DailyIssueSummary } from "../api/types";
import { formatFull, formatRelative, isSafeUrl, plural, sourceLabel } from "../lib/format";

interface DailyPageProps {
  issues: DailyIssueSummary[];
  issue: DailyIssueDetail | null;
  status: "loading" | "ready" | "error";
  error: string | null;
  generating: boolean;
  onSelectIssue: (issueId: number) => void;
  onGenerate: () => void;
  onExport: (issueId: number) => void;
  onOpenArticle: (item: DailyIssueItemOut) => void;
  onToggleRead: (item: DailyIssueItemOut) => void;
  onToggleFavorite: (item: DailyIssueItemOut) => void;
  onRetry: () => void;
}

export function DailyPage({
  issues, issue, status, error, generating,
  onSelectIssue, onGenerate, onExport, onOpenArticle, onToggleRead, onToggleFavorite, onRetry,
}: DailyPageProps) {
  const total = issue ? issue.sections.reduce((sum, sec) => sum + sec.items.length, 0) : 0;

  return (
    <div className="page daily-page">
      <header className="daily-header">
        <div>
          <h1>DAILY</h1>
          {issue && (
            <p className="meta">
              Numéro du {issue.issue_date}
              {issue.revision > 1 ? ` · révision ${issue.revision}` : ""}
              {` · ${plural(total, "article")}`}
              {issue.exported_path ? " · Exporté iCloud" : ""}
            </p>
          )}
        </div>
        <div className="daily-actions">
          {issues.length > 0 && (
            <select
              aria-label="Numéro DAILY"
              value={issue?.id ?? issues[0]!.id}
              onChange={(event) => onSelectIssue(Number(event.target.value))}
            >
              {issues.map((item) => (
                <option key={item.id} value={item.id}>
                  {item.issue_date}{item.revision > 1 ? ` (rév. ${item.revision})` : ""} — {plural(item.item_count, "article")}
                </option>
              ))}
            </select>
          )}
          {issue?.has_html && (
            <>
              <a className="button-link" href={dailyHtmlUrl(issue.id)} target="_blank" rel="noopener noreferrer">
                Version HTML
              </a>
              <button type="button" onClick={() => onExport(issue.id)}>
                Exporter iCloud
              </button>
            </>
          )}
          <button type="button" className="primary" onClick={onGenerate} disabled={generating}>
            {generating ? "Génération…" : "Récap"}
          </button>
        </div>
      </header>

      {status === "error" && (
        <div className="panel" role="alert">
          <p className="error">{error}</p>
          <button type="button" onClick={onRetry}>Réessayer</button>
        </div>
      )}

      {status === "loading" && <p className="muted" role="status">Chargement…</p>}

      {status === "ready" && !issue && (
        <div className="panel">
          <p className="muted">
            Aucun numéro DAILY généré pour l'instant. Cliquez sur « Récap » pour créer le briefing du jour.
          </p>
        </div>
      )}

      {status === "ready" && issue && (
        <>
          {issue.sections.length > 1 && (
            <nav className="daily-toc" aria-label="Rubriques DAILY">
              {issue.sections.map((section) => (
                <button
                  key={section.key}
                  type="button"
                  className="chip"
                  onClick={() => document.getElementById(`daily-sec-${section.key}`)?.scrollIntoView?.()}
                >
                  {section.label} ({section.items.length})
                </button>
              ))}
            </nav>
          )}

          {issue.sections.map((section) => (
            <section key={section.key} id={`daily-sec-${section.key}`} className="daily-section" aria-label={section.label}>
              <h2>{section.label}</h2>
              <ul className="daily-items">
                {section.items.map((item) => {
                  const when = item.published_at ?? item.first_seen_at;
                  return (
                    <li key={item.id} className="panel daily-item" data-read={item.is_read}>
                      <h3>
                        {!item.is_read && <span className="dot" role="img" aria-label="non lu" />}
                        {isSafeUrl(item.url) ? (
                          <a
                            href={item.url}
                            target="_blank"
                            rel="noopener noreferrer"
                            onClick={(event) => {
                              event.preventDefault();
                              onOpenArticle(item);
                            }}
                          >
                            {item.title}
                          </a>
                        ) : (
                          item.title
                        )}
                      </h3>
                      <p className="meta">
                        {sourceLabel(item.sources)}
                        {" · "}
                        <time dateTime={when} title={formatFull(when)}>{formatRelative(when)}</time>
                        {item.category_label ? ` · ${item.category_label}` : ""}
                      </p>
                      {item.description && <p className="daily-desc">{item.description}</p>}
                      {item.reason_snapshot && <p className="eval-reason">{item.reason_snapshot}</p>}
                      <div className="actions">
                        <button type="button" onClick={() => onOpenArticle(item)}>Ouvrir l'article</button>
                        <button type="button" aria-pressed={item.is_favorite} onClick={() => onToggleFavorite(item)}>
                          {item.is_favorite ? "★ Retirer des favoris" : "☆ Ajouter aux favoris"}
                        </button>
                        <button type="button" onClick={() => onToggleRead(item)}>
                          {item.is_read ? "Marquer comme non lu" : "Marquer comme lu"}
                        </button>
                      </div>
                    </li>
                  );
                })}
              </ul>
            </section>
          ))}
        </>
      )}
    </div>
  );
}
