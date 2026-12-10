"""Routes DAILY : génération et consultation des numéros figés, journal HTML et export iCloud."""
from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import HTMLResponse

from app.api.deps import DB
from app.api.models import DailyExportResult, DailyGenerateResult, DailyIssueDetail, DailyIssueSummary
from app.core.config import resolve_path
from app.export.icloud import export_issue_to_icloud
from app.journal.archive import generate_daily_issue, list_issues, load_issue

router = APIRouter(prefix="/api/daily", tags=["daily"])

_JOURNAL_CSP = "default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; frame-ancestors 'none'"


@router.get("/issues", response_model=list[DailyIssueSummary], summary="Liste des numéros DAILY (archives)")
def get_daily_issues(db: DB, limit: int = Query(60, ge=1, le=365)) -> list[dict]:
    return list_issues(db, limit=limit)


@router.get("/issues/{issue_id}", response_model=DailyIssueDetail, summary="Contenu figé d'un numéro DAILY")
def get_daily_issue(issue_id: int, db: DB) -> dict:
    issue = load_issue(db, issue_id)
    if issue is None:
        raise HTTPException(404, "numéro DAILY introuvable")
    return issue


@router.post("/generate", response_model=DailyGenerateResult, summary="Générer le numéro DAILY du jour")
def post_generate_daily(request: Request, db: DB) -> dict:
    settings = request.app.state.settings
    issue = generate_daily_issue(db, settings)
    if issue is None:
        return {"created": False, "issue": None, "message": "Aucun article retenu pour DAILY aujourd'hui."}
    rev = f" (révision {issue['revision']})" if issue["revision"] > 1 else ""
    message = f"Récap du {issue['issue_date']}{rev} généré."
    outcome = export_issue_to_icloud(db, issue["id"], settings)
    if outcome.exported:
        issue = load_issue(db, issue["id"])
        message += " Exporté vers iCloud."
    elif outcome.configured and outcome.error:
        message += f" Export iCloud impossible : {outcome.error}."
    return {"created": True, "issue": issue, "message": message}


@router.post("/issues/{issue_id}/export", response_model=DailyExportResult, summary="Exporter un numéro vers iCloud Drive")
def post_export_daily(issue_id: int, request: Request, db: DB) -> dict:
    if load_issue(db, issue_id) is None:
        raise HTTPException(404, "numéro DAILY introuvable")
    outcome = export_issue_to_icloud(db, issue_id, request.app.state.settings)
    if not outcome.configured:
        return {
            "configured": False,
            "exported": False,
            "exported_path": None,
            "message": "Dossier iCloud non configuré ([export] icloud_dir dans config/settings.local.toml).",
        }
    if outcome.exported:
        return {
            "configured": True,
            "exported": True,
            "exported_path": outcome.exported_path,
            "message": f"Exporté vers iCloud ({outcome.exported_path}).",
        }
    return {
        "configured": True,
        "exported": False,
        "exported_path": None,
        "message": f"Échec de l'export iCloud : {outcome.error}.",
    }


@router.get("/issues/{issue_id}/html", response_class=HTMLResponse, summary="Journal HTML autonome d'un numéro DAILY")
def get_daily_issue_html(issue_id: int, request: Request, db: DB) -> HTMLResponse:
    row = db.execute("SELECT html_path FROM daily_issues WHERE id = ?", (issue_id,)).fetchone()
    if row is None:
        raise HTTPException(404, "numéro DAILY introuvable")
    if not row["html_path"]:
        raise HTTPException(404, "fichier HTML absent pour ce numéro")
    archive_dir = resolve_path(request.app.state.settings["paths"]["archive_dir"]).resolve()
    target = (archive_dir / row["html_path"]).resolve()
    if not target.is_relative_to(archive_dir) or not target.is_file():
        raise HTTPException(404, "fichier HTML introuvable")
    return HTMLResponse(
        target.read_text(encoding="utf-8"),
        headers={"Content-Security-Policy": _JOURNAL_CSP, "X-Content-Type-Options": "nosniff"},
    )
