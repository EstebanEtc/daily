"""Standalone JavaScript-free DAILY HTML generator and archive index.

Constraints:
  * Zero JavaScript (reliable in iOS Files preview and offline reading).
  * Inline CSS, mobile-first, light/dark mode.
  * Anchor navigation between the 4 sections, relative links for the archive index.
  * Feed content is strictly escaped; only http(s) URLs become links.
"""
from __future__ import annotations

import html
from datetime import date, datetime
from urllib.parse import urlsplit

_DAYS_EN = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
_MONTHS_EN = (
    "", "January", "February", "March", "April", "May", "June",
    "July", "August", "September", "October", "November", "December",
)

_CSS = """
:root {
  color-scheme: light dark;
  --bg: #EEEADE; --surface: #F9F6EE; --text: #1D3C4A; --muted: #4B6B73;
  --border: #DDD7C5; --accent: #375056; --pill: #E5E0D0;
}
@media (prefers-color-scheme: dark) {
  :root {
    --bg: #10222B; --surface: #172F3B; --text: #F5EFE1; --muted: #C7C1B2;
    --border: #264553; --accent: #EEEADE; --pill: #21404E;
  }
}
* { box-sizing: border-box; }
body {
  margin: 0; padding: 16px; background: var(--bg); color: var(--text);
  font: 16px/1.6 -apple-system, BlinkMacSystemFont, "Segoe UI", system-ui, sans-serif;
}
.wrap { max-width: 720px; margin: 0 auto 48px; }
header { border-bottom: 2px solid var(--text); padding-bottom: 14px; margin-bottom: 20px; }
.brand { font-size: 13px; font-weight: 800; letter-spacing: 0.14em; color: var(--accent); margin: 0 0 4px; }
h1 { font-size: 26px; line-height: 1.2; margin: 0 0 6px; }
.meta { color: var(--muted); font-size: 14px; margin: 0; }
.toc { display: flex; flex-wrap: wrap; gap: 8px; margin-top: 14px; }
.toc a {
  text-decoration: none; font-size: 13.5px; font-weight: 600;
  padding: 4px 10px; border-radius: 999px; background: var(--pill); color: var(--accent);
}
section { margin-top: 28px; }
.sec-head { display: flex; justify-content: space-between; align-items: baseline; border-bottom: 1px solid var(--border); padding-bottom: 6px; margin-bottom: 14px; }
h2 { font-size: 18px; margin: 0; text-transform: uppercase; letter-spacing: 0.05em; }
.top-link { font-size: 13px; color: var(--muted); text-decoration: none; }
article { background: var(--surface); border: 1px solid var(--border); border-radius: 10px; padding: 14px 16px; margin-bottom: 12px; }
article h3 { font-size: 18px; line-height: 1.35; margin: 0 0 6px; }
article h3 a { color: inherit; text-decoration: none; }
article h3 a:hover { color: var(--accent); text-decoration: underline; }
.art-meta { font-size: 13px; color: var(--muted); margin: 0 0 8px; }
.desc { margin: 0 0 8px; white-space: pre-line; }
.reason { margin: 0; font-size: 14px; color: var(--muted); border-left: 3px solid var(--accent); padding-left: 10px; }
footer { margin-top: 36px; padding-top: 14px; border-top: 1px solid var(--border); font-size: 14px; color: var(--muted); display: flex; justify-content: space-between; flex-wrap: wrap; gap: 8px; }
a { color: var(--accent); }
.archive-list { list-style: none; padding: 0; margin: 0; }
.archive-list li { background: var(--surface); border: 1px solid var(--border); border-radius: 8px; padding: 12px 14px; margin-bottom: 10px; display: flex; justify-content: space-between; align-items: center; gap: 12px; }
.archive-list a { font-weight: 600; text-decoration: none; }
"""


def _esc(value: str | None) -> str:
    return html.escape(value or "", quote=True)


def _is_safe_url(url: str | None) -> bool:
    if not url:
        return False
    try:
        parsed = urlsplit(url)
    except ValueError:
        return False
    return parsed.scheme.lower() in {"http", "https"} and bool(parsed.netloc)


def format_issue_date(issue_date: str) -> str:
    day = date.fromisoformat(issue_date)
    return f"{_DAYS_EN[day.weekday()]}, {_MONTHS_EN[day.month]} {day.day}, {day.year}"


def _format_article_time(published_at: str | None, first_seen_at: str | None) -> str:
    raw = published_at or first_seen_at
    if not raw:
        return ""
    try:
        moment = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        return f"{_MONTHS_EN[moment.month][:3]} {moment.day:02d}, {moment.year}"
    except ValueError:
        return ""


def _plural(count: int) -> str:
    return f"{count} article" if count == 1 else f"{count} articles"


def _source_names(sources: list[dict]) -> str:
    names = [s["name"] for s in sources if s.get("name")]
    return ", ".join(names) if names else "Unknown source"


def render_issue_html(issue: dict) -> str:
    """Produce standalone HTML for a DAILY issue (format returned by ``load_issue``)."""
    issue_date = issue["issue_date"]
    revision = issue["revision"]
    sections = issue["sections"]
    total = sum(len(section["items"]) for section in sections)
    rev_note = f" · revision {revision}" if revision > 1 else ""
    date_label = format_issue_date(issue_date)

    toc_links = "".join(
        f'<a href="#{_esc(sec["key"])}">{_esc(sec["label"])} ({len(sec["items"])})</a>'
        for sec in sections
    )

    sections_html = []
    for sec in sections:
        articles_html = []
        for item in sec["items"]:
            title_escaped = _esc(item["title"])
            if _is_safe_url(item.get("url")):
                title_html = f'<a href="{_esc(item["url"])}" target="_blank" rel="noopener noreferrer">{title_escaped}</a>'
            else:
                title_html = title_escaped

            meta_parts = [_source_names(item.get("sources", []))]
            when = _format_article_time(item.get("published_at"), item.get("first_seen_at"))
            if when:
                meta_parts.append(when)
            if item.get("category_label"):
                meta_parts.append(item["category_label"])
            meta_line = _esc(" · ".join(meta_parts))

            desc_html = f'<p class="desc">{_esc(item["description"])}</p>' if item.get("description") else ""
            reason_html = f'<p class="reason">{_esc(item["reason_snapshot"])}</p>' if item.get("reason_snapshot") else ""
            articles_html.append(
                f"<article><h3>{title_html}</h3>"
                f'<p class="art-meta">{meta_line}</p>'
                f"{desc_html}{reason_html}</article>"
            )

        sections_html.append(
            f'<section id="{_esc(sec["key"])}">'
            f'<div class="sec-head"><h2>{_esc(sec["label"])}</h2><a class="top-link" href="#top">↑ Back to top</a></div>'
            f'{"".join(articles_html)}</section>'
        )

    return (
        "<!DOCTYPE html>\n"
        '<html lang="en">\n'
        "<head>\n"
        '<meta charset="utf-8">\n'
        '<meta name="viewport" content="width=device-width, initial-scale=1">\n'
        f"<title>DAILY — {_esc(date_label)}</title>\n"
        f"<style>{_CSS}</style>\n"
        "</head>\n"
        "<body>\n"
        '<div class="wrap" id="top">\n'
        "<header>\n"
        '<p class="brand">DAILY</p>\n'
        f"<h1>{_esc(date_label)}</h1>\n"
        f'<p class="meta">{_plural(total)}{_esc(rev_note)} · <a href="index.html">Archives</a></p>\n'
        f'<nav class="toc" aria-label="DAILY sections">{toc_links}</nav>\n'
        "</header>\n"
        f'<main>{"".join(sections_html)}</main>\n'
        "<footer>"
        '<span>Generated locally by DAILY</span>'
        '<a href="index.html">All issues</a>'
        "</footer>\n"
        "</div>\n"
        "</body>\n"
        "</html>\n"
    )


def _is_safe_archive_filename(filename: str | None) -> bool:
    if not filename or not filename.endswith(".html"):
        return False
    if "/" in filename or "\\" in filename or ":" in filename or ".." in filename:
        return False
    return True


def render_archive_index_html(issues: list[dict]) -> str:
    """Produce ``index.html`` listing archived DAILY issues with relative links."""
    items_html = []
    latest_link = ""
    for issue in issues:
        filename = issue.get("html_path")
        if not _is_safe_archive_filename(filename):
            continue
        date_label = format_issue_date(issue["issue_date"])
        rev_note = f" (revision {issue['revision']})" if issue["revision"] > 1 else ""
        count = _plural(issue["item_count"])
        if not latest_link:
            latest_link = f'<nav class="toc"><a href="{_esc(filename)}">Latest issue: {_esc(date_label)}</a></nav>\n'
        items_html.append(
            "<li>"
            f'<a href="{_esc(filename)}">{_esc(date_label)}{_esc(rev_note)}</a>'
            f'<span class="meta">{_esc(count)}</span>'
            "</li>"
        )
    content = (
        f'<ul class="archive-list">{"".join(items_html)}</ul>'
        if items_html
        else '<p class="meta">No issues generated yet.</p>'
    )
    issue_count_label = f"{len(items_html)} issue" if len(items_html) == 1 else f"{len(items_html)} issues"
    return (
        "<!DOCTYPE html>\n"
        '<html lang="en">\n'
        "<head>\n"
        '<meta charset="utf-8">\n'
        '<meta name="viewport" content="width=device-width, initial-scale=1">\n'
        "<title>DAILY — Archives</title>\n"
        f"<style>{_CSS}</style>\n"
        "</head>\n"
        "<body>\n"
        '<div class="wrap">\n'
        "<header>\n"
        '<p class="brand">DAILY</p>\n'
        "<h1>Archives</h1>\n"
        f'<p class="meta">{issue_count_label}</p>\n'
        f"{latest_link}"
        "</header>\n"
        f"<main>{content}</main>\n"
        "</div>\n"
        "</body>\n"
        "</html>\n"
    )
