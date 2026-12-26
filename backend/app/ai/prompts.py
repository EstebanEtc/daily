"""Build messages sent to the model.

Security rule: article content is untrusted data. It is placed inside a delimited block in the
user message, never in the instructions, and delimiter tags inside it are neutralized so an article
cannot break out of its block.

Cleaning applied here affects ONLY what is sent to the model: the title and description displayed
to the user remain verbatim from the source.
"""
from __future__ import annotations

import re
from pathlib import Path

MAX_DESCRIPTION_CHARS = 1200

# Repetitive boilerplate added by some feeds around the real description.
_BOILERPLATE_PATTERNS = (
    re.compile(r"^\s*Nature, Published online: [^;]{3,40}; doi:\S+\s*"),
    re.compile(r"\s*The post .{0,300}? appeared first on .{0,100}$", re.DOTALL),
)
_DELIMITER = re.compile(r"</?\s*article\b[^>]*>?", re.IGNORECASE)


def load_text(path: Path) -> str:
    return path.read_text(encoding="utf-8").strip()


def clean_description_for_prompt(description: str | None, max_chars: int = MAX_DESCRIPTION_CHARS) -> str:
    """Strip boilerplate prefixes/suffixes from feeds and cap length (prompt input only)."""
    text = description or ""
    for pattern in _BOILERPLATE_PATTERNS:
        text = pattern.sub("", text)
    text = text.strip()
    return text if len(text) <= max_chars else text[:max_chars].rstrip() + "…"


def neutralize_delimiters(text: str) -> str:
    """Remove any <article> or </article> tag from untrusted text."""
    return _DELIMITER.sub("[tag removed]", text)


def scale_description(scale_max: int) -> str:
    if scale_max == 10:
        return (
            "Both scores are integers from 0 to 10.\n"
            "- relevance_score: 0-2 = off-topic or dismiss; 3-5 = low interest; 6-7 = interesting; "
            "8-10 = highly relevant.\n"
            "- importance_score: 0-4 = routine; 5-7 = notable but not essential; 8-10 = must-read for the "
            "morning briefing. Reserve 8 and above for genuinely major news."
        )
    if scale_max == 3:
        return (
            "Both scores are integers from 0 to 3.\n"
            "- relevance_score: 0 = off-topic; 1 = low interest; 2 = interesting; 3 = highly relevant.\n"
            "- importance_score: 0 = routine; 1 = notable but minor; 2 = important; 3 = essential, must-read "
            "for the morning briefing. Reserve 3 for genuinely major news."
        )
    raise ValueError(f"unsupported scale: 0-{scale_max}")


def format_categories(categories: list[dict]) -> str:
    return "\n".join(
        f"- {item['key']}: {item['label']}"
        + (f" (section {item['daily_section']})" if item.get("daily_section") else " (no section)")
        for item in categories
    )


def format_article_block(article: dict) -> str:
    """<article> block containing only the article data (title, source, date, description)."""
    description = neutralize_delimiters(clean_description_for_prompt(article.get("description")))
    lines = [
        "<article>",
        f"Title: {neutralize_delimiters(article['title'])}",
        f"Source: {neutralize_delimiters(article.get('source_name') or 'unknown')}",
        f"Date: {article.get('published_at') or 'unknown'}",
        f"Description: {description or '(none)'}",
        "</article>",
    ]
    return "\n".join(lines)


def build_messages(
    template: str, profile: str, categories: list[dict], article: dict, scale_max: int = 10
) -> list[dict]:
    """Messages (system + user) to evaluate an article."""
    system = (
        template.replace("{{scale_description}}", scale_description(scale_max))
        .replace("{{profile}}", profile.strip())
        .replace("{{categories}}", format_categories(categories))
    )
    if "{{" in system:
        raise ValueError("prompt template contains an unresolved placeholder")
    return [
        {"role": "system", "content": system},
        {"role": "user", "content": "Evaluate the following article.\n\n" + format_article_block(article)},
    ]
