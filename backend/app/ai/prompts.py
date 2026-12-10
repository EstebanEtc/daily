"""Construction des messages envoyés au modèle.

Règle de sécurité : le contenu d'un article est une donnée non fiable. Il est placé dans un bloc
délimité dans le message utilisateur, jamais dans les consignes, et les marqueurs de délimitation
y sont neutralisés pour qu'un article ne puisse pas « sortir » de son bloc.

Le nettoyage appliqué ici ne concerne QUE ce qui est envoyé au modèle : le titre et la description
affichés à l'utilisateur restent ceux de la source.
"""
from __future__ import annotations

import re
from pathlib import Path

MAX_DESCRIPTION_CHARS = 1200

# Parasites répétitifs ajoutés par certains flux autour de la vraie description.
_BOILERPLATE_PATTERNS = (
    re.compile(r"^\s*Nature, Published online: [^;]{3,40}; doi:\S+\s*"),
    re.compile(r"\s*The post .{0,300}? appeared first on .{0,100}$", re.DOTALL),
)
_DELIMITER = re.compile(r"</?\s*article\b[^>]*>?", re.IGNORECASE)


def load_text(path: Path) -> str:
    return path.read_text(encoding="utf-8").strip()


def clean_description_for_prompt(description: str | None, max_chars: int = MAX_DESCRIPTION_CHARS) -> str:
    """Retire les préfixes/suffixes parasites des flux et borne la longueur (envoi au modèle uniquement)."""
    text = description or ""
    for pattern in _BOILERPLATE_PATTERNS:
        text = pattern.sub("", text)
    text = text.strip()
    return text if len(text) <= max_chars else text[:max_chars].rstrip() + "…"


def neutralize_delimiters(text: str) -> str:
    """Supprime toute balise <article> ou </article> du texte non fiable."""
    return _DELIMITER.sub("[balise retirée]", text)


def scale_description(scale_max: int) -> str:
    if scale_max == 10:
        return (
            "Les deux scores sont des entiers de 0 à 10.\n"
            "- relevance_score : 0-2 = hors sujet ou à écarter ; 3-5 = intérêt faible ; 6-7 = intéressant ; "
            "8-10 = très pertinent.\n"
            "- importance_score : 0-4 = ordinaire ; 5-7 = notable mais pas essentiel ; 8-10 = à lire dans le "
            "briefing du matin. Réserve 8 et plus aux informations réellement marquantes."
        )
    if scale_max == 3:
        return (
            "Les deux scores sont des entiers de 0 à 3.\n"
            "- relevance_score : 0 = hors sujet ; 1 = intérêt faible ; 2 = intéressant ; 3 = très pertinent.\n"
            "- importance_score : 0 = ordinaire ; 1 = notable mais mineur ; 2 = important ; 3 = essentiel, à lire "
            "dans le briefing du matin. Réserve 3 aux informations réellement marquantes."
        )
    raise ValueError(f"échelle non prévue : 0-{scale_max}")


def format_categories(categories: list[dict]) -> str:
    return "\n".join(
        f"- {item['key']} : {item['label']}"
        + (f" (rubrique {item['daily_section']})" if item.get("daily_section") else " (aucune rubrique)")
        for item in categories
    )


def format_article_block(article: dict) -> str:
    """Bloc <article> contenant les seules données de l'article (titre, source, date, description)."""
    description = neutralize_delimiters(clean_description_for_prompt(article.get("description")))
    lines = [
        "<article>",
        f"Titre : {neutralize_delimiters(article['title'])}",
        f"Source : {neutralize_delimiters(article.get('source_name') or 'inconnue')}",
        f"Date : {article.get('published_at') or 'inconnue'}",
        f"Description : {description or '(aucune)'}",
        "</article>",
    ]
    return "\n".join(lines)


def build_messages(
    template: str, profile: str, categories: list[dict], article: dict, scale_max: int = 10
) -> list[dict]:
    """Messages (système + utilisateur) pour évaluer un article."""
    system = (
        template.replace("{{scale_description}}", scale_description(scale_max))
        .replace("{{profile}}", profile.strip())
        .replace("{{categories}}", format_categories(categories))
    )
    if "{{" in system:
        raise ValueError("le gabarit de prompt contient un paramètre non résolu")
    return [
        {"role": "system", "content": system},
        {"role": "user", "content": "Évalue l'article suivant.\n\n" + format_article_block(article)},
    ]
