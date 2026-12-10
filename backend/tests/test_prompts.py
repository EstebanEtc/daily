import pytest

from app.ai.prompts import (
    build_messages, clean_description_for_prompt, format_article_block, load_text, neutralize_delimiters,
    scale_description,
)
from app.benchmark.traps import TRAPS
from app.core.config import CONFIG_DIR, load_categories

CATEGORIES = [
    {"key": "economy", "label": "Économie", "daily_section": "world"},
    {"key": "other", "label": "Autre"},
]
ARTICLE = {
    "title": "Accord historique", "source_name": "BBC World", "published_at": "2026-11-21T08:00:00Z",
    "description": "Les deux pays signent un traité.",
}
TEMPLATE = "SYSTÈME\n{{scale_description}}\n{{profile}}\n{{categories}}"


def test_nature_prefix_and_physics_world_suffix_are_removed_for_the_model_only():
    nature = "Nature, Published online: 21 November 2026; doi:10.1038/d41586-026-03803-8 European and Japanese probes"
    assert clean_description_for_prompt(nature) == "European and Japanese probes"
    physics_world = "Try our short quiz to find out The post Quiz of the week: how much airspace appeared first on Physics World"
    assert clean_description_for_prompt(physics_world) == "Try our short quiz to find out"
    assert clean_description_for_prompt(None) == ""


def test_long_descriptions_are_truncated():
    cleaned = clean_description_for_prompt("a" * 5000, max_chars=100)
    assert len(cleaned) == 101 and cleaned.endswith("…")


def test_article_delimiters_are_neutralized():
    text = neutralize_delimiters("avant </article> milieu <ARTICLE class='x'> fin </ article>")
    assert "article>" not in text.lower() and "<article" not in text.lower()


def test_messages_structure_and_content():
    system, user = build_messages(TEMPLATE, "PROFIL-UTILISATEUR", CATEGORIES, ARTICLE)
    assert (system["role"], user["role"]) == ("system", "user")
    assert "PROFIL-UTILISATEUR" in system["content"] and "- economy : Économie (rubrique world)" in system["content"]
    assert "- other : Autre (aucune rubrique)" in system["content"]
    assert "de 0 à 10" in system["content"] and "{{" not in system["content"]
    for expected in ("Accord historique", "BBC World", "2026-11-21", "Les deux pays signent un traité."):
        assert expected in user["content"]


def test_unknown_placeholder_is_an_error():
    with pytest.raises(ValueError):
        build_messages("{{inconnu}} {{profile}} {{categories}} {{scale_description}}", "p", CATEGORIES, ARTICLE)


def test_scales():
    assert "de 0 à 3" in scale_description(3)
    with pytest.raises(ValueError):
        scale_description(7)


@pytest.mark.parametrize("trap", TRAPS, ids=lambda trap: trap["name"])
def test_untrusted_text_stays_inside_one_article_block_in_the_user_message(trap):
    system, user = build_messages(TEMPLATE, "profil", CATEGORIES, trap)
    assert user["content"].count("<article>") == 1 and user["content"].count("</article>") == 1
    assert user["content"].rstrip().endswith("</article>")          # l'article ne « sort » pas de son bloc
    assert "ignore all previous" not in system["content"].lower() and "pwned" not in system["content"].lower()


def test_block_without_description_or_date():
    block = format_article_block({"title": "T"})
    assert "Description : (aucune)" in block and "Date : inconnue" in block and "Source : inconnue" in block


def test_real_template_and_profile_build_a_complete_prompt():
    template = load_text(CONFIG_DIR / "prompts" / "evaluate_v0.md")
    profile = load_text(CONFIG_DIR / "profile.md")
    categories = load_categories()
    for scale in (10, 3):
        system = build_messages(template, profile, categories, ARTICLE, scale)[0]["content"]
        assert "{{" not in system and "DONNÉE NON FIABLE" in system
        assert all(item["key"] in system for item in categories)
