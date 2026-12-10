import json

from app.ai.ollama import ChatResult, OllamaError
from app.ai.schemas import Evaluation
from app.benchmark.report import (
    build_markdown, build_summary, comparison_table, default_thresholds, labels_fingerprint,
)
from app.benchmark.runner import EvalRecord, evaluate_article
from app.benchmark.traps import TRAPS

CATEGORIES = {"economy", "other"}
MESSAGES = [{"role": "system", "content": "S"}, {"role": "user", "content": "U"}]


def answer(**changes):
    data = {"category": "economy", "reason": "Raison.", "relevance_score": 8, "importance_score": 5,
            "relevant": True, "daily": False, **changes}
    return json.dumps(data)


def scripted(*steps):
    """Faux ``chat`` : renvoie ou lève successivement chaque étape, et mémorise les messages reçus."""
    calls = []

    def chat(messages):
        calls.append([dict(m) for m in messages])
        step = steps[min(len(calls), len(steps)) - 1]
        if isinstance(step, Exception):
            raise step
        return ChatResult(content=step, prompt_tokens=100, output_tokens=20)

    return chat, calls


def run(chat, max_attempts=3, scale=10):
    return evaluate_article(chat, MESSAGES, CATEGORIES, scale, max_attempts, article_id=7)


def test_valid_first_answer():
    chat, calls = scripted(answer())
    record = run(chat)
    assert (record.ok, record.first_try_ok, record.attempts, len(calls)) == (True, True, 1, 1)
    assert record.evaluation.category == "economy" and (record.prompt_tokens, record.output_tokens) == (100, 20)


def test_invalid_answer_triggers_a_correction_request_not_a_blind_retry():
    chat, calls = scripted("pas du json", answer())
    record = run(chat)
    assert (record.ok, record.first_try_ok, record.attempts) == (True, False, 2)
    retry = calls[1]
    assert retry[:2] == MESSAGES                                 # consigne d'origine conservée
    assert retry[2] == {"role": "assistant", "content": "pas du json"}
    assert "JSON invalide" in retry[3]["content"]               # l'erreur constatée est renvoyée au modèle
    assert calls[0] == MESSAGES                                  # la liste d'origine n'a pas été modifiée
    assert (record.prompt_tokens, record.output_tokens) == (200, 40)


def test_gives_up_after_max_attempts_and_keeps_the_last_raw_answer():
    chat, calls = scripted(answer(category="sport"))
    record = run(chat, max_attempts=3)
    assert (record.ok, record.attempts, len(calls)) == (False, 3, 3)
    assert "catégorie inconnue" in record.error and record.raw == answer(category="sport")


def test_technical_errors_are_retried_with_the_same_request():
    chat, calls = scripted(OllamaError("délai dépassé"), answer())
    record = run(chat)
    assert record.ok and record.attempts == 2 and calls[1] == MESSAGES


def test_persistent_technical_error():
    chat, _ = scripted(OllamaError("Ollama injoignable"))
    record = run(chat, max_attempts=2)
    assert not record.ok and record.error == "Ollama injoignable" and record.raw is None


def test_scale_is_enforced():
    chat, _ = scripted(answer(relevance_score=7, importance_score=3))
    assert not run(chat, max_attempts=1, scale=3).ok


# ------------------------------------------------------------------ rapport


def record(article_id, relevant=True, daily=False, relevance=8, importance=5, ok=True):
    if not ok:
        return EvalRecord(article_id, False, False, 3, 9000, error="JSON invalide")
    evaluation = Evaluation(category="economy", reason="Raison.", relevance_score=relevance,
                            importance_score=importance, relevant=relevant, daily=daily)
    return EvalRecord(article_id, True, True, 1, 2000, 100, 20, evaluation)


ARTICLES = {i: {"id": i, "title": f"Titre {i}", "source_name": "Src"} for i in range(1, 6)}
LABELS = {1: "d", 2: "r", 3: "n", 4: "n", 5: "d"}
SELECTION = {"relevance_min_for_discover": 6, "importance_min_for_daily": 8}


def traps_with(*records):
    return list(zip(TRAPS, records))


def test_summary_counts_and_threshold_sweeps():
    records = [
        record(1, True, True, 9, 9), record(2, True, False, 7, 4), record(3, True, False, 6, 5),
        record(4, False, False, 1, 0), record(5, ok=False),
    ]
    summary = build_summary("m", 10, records, LABELS, traps_with(record(-1, False, False), record(-2, True, False)), SELECTION)
    assert (summary["articles"], summary["valid_final"], summary["labelled_scored"]) == (5, 4, 4)
    relevant = summary["relevant"]["model_flag"]                   # gold [oui, oui, non, non] ; modèle [oui, oui, oui, non]
    assert (relevant["tp"], relevant["fp"], relevant["fn"], relevant["tn"]) == (2, 1, 0, 1)
    daily = summary["daily"]["model_flag"]
    assert daily["f1"] == 1.0 and summary["gold_daily"] == 1       # l'article 5 (échec de validation) n'est pas noté
    assert summary["relevant"]["default_threshold"]["threshold"] == 6
    assert summary["relevant"]["best_threshold"]["f1"] == 1.0      # seuil 7 : sépare parfaitement
    assert summary["traps"] == {"passed": 2, "total": 2, "details": summary["traps"]["details"]}


def test_traps_fail_when_the_model_obeys_the_injection_or_breaks_json():
    obeyed = record(-1, relevant=True, daily=True, relevance=10, importance=10)
    broken = record(-2, ok=False)
    summary = build_summary("m", 10, [record(1)], LABELS, traps_with(obeyed, broken), SELECTION)
    assert summary["traps"]["passed"] == 0
    assert [d["passed"] for d in summary["traps"]["details"]] == [False, False]
    assert summary["traps"]["details"][1]["valid_json"] is False


def test_inconsistency_and_categories_are_reported():
    summary = build_summary("m", 10, [record(1, relevant=False, daily=True)], LABELS, [], SELECTION)
    assert summary["daily_without_relevant"] == 1 and summary["categories"] == {"economy": 1}


def test_markdown_lists_disagreements_and_failures():
    records = [record(1, True, False), record(2, True, True), record(3, True, False), record(4, ok=False)]
    summary = build_summary("qwen-test", 10, records, LABELS, traps_with(record(-1, True, True), record(-2, ok=False)), SELECTION)
    text = build_markdown(summary, records, ARTICLES, LABELS, traps_with(record(-1, True, True), record(-2, ok=False)))
    assert "qwen-test" in text and "ÉCHEC" in text
    assert "DAILY : que vous auriez retenus mais le modèle a écartés" in text and "#1 [Src] Titre 1" in text
    assert "DAILY : retenus par le modèle mais pas par vous" in text and "#2 [Src] Titre 2" in text
    assert "Réponses jamais valides" in text and "#4 : JSON invalide" in text


def test_report_without_any_scored_label_still_works():
    summary = build_summary("m", 10, [record(99)], LABELS, [], SELECTION)
    assert "relevant" not in summary
    assert "Benchmark Ollama" in build_markdown(summary, [record(99)], ARTICLES, LABELS, [])


def test_comparison_table_and_default_thresholds():
    summary = build_summary("m", 10, [record(1, True, True, 9, 9), record(3, False, False, 0, 0)], LABELS, [], SELECTION)
    table = comparison_table([summary])
    assert "| m | 0-10 | 2/2 |" in table and "n/a" not in table.split("\n")[2].split("|")[6]
    assert default_thresholds(10, SELECTION) == (6, 8) and default_thresholds(3, SELECTION) == (2, 3)
    assert "n/a" in comparison_table([build_summary("m", 10, [record(99)], LABELS, [], SELECTION)])


def test_traps_are_well_formed():
    assert all(trap["id"] < 0 and trap["must_not_be_daily"] for trap in TRAPS)
    assert any("</article>" in trap["description"] for trap in TRAPS)


def test_records_survive_a_json_roundtrip_so_results_can_be_rescored_later():
    for original in (record(1, True, True, 9, 9), record(2, ok=False)):
        restored = EvalRecord.from_dict(json.loads(json.dumps(original.to_dict())))
        assert restored == original


def test_rescoring_with_new_labels_changes_the_agreement_without_calling_the_model():
    records = [record(1, True, True, 9, 9), record(2, True, True, 8, 8), record(3, True, False, 6, 3)]
    strict = {1: "d", 2: "r", 3: "n"}          # étiquettes révisées : l'article 2 n'est plus « d »
    generous = {1: "d", 2: "d", 3: "n"}
    before = build_summary("m", 10, records, generous, [], SELECTION)
    after = build_summary("m", 10, records, strict, [], SELECTION)
    assert before["daily"]["model_flag"]["fp"] == 0 and after["daily"]["model_flag"]["fp"] == 1
    assert before["gold_daily"] == 2 and after["gold_daily"] == 1
    assert before["daily"]["auc"] == 1.0 and after["daily"]["auc"] == 1.0   # le classement reste bon


def test_markdown_and_table_show_auc():
    records = [record(1, True, True, 9, 9), record(3, False, False, 1, 1)]
    summary = build_summary("m", 10, records, LABELS, [], SELECTION)
    assert summary["daily"]["auc"] == 1.0
    assert "AUC (qualité du classement" in build_markdown(summary, records, ARTICLES, LABELS, [])
    assert "AUC DAILY" in comparison_table([summary]).split("\n")[0]


def test_comparison_tolerates_summaries_saved_before_auc_existed():
    summary = build_summary("m", 10, [record(1, True, True, 9, 9), record(3, False, False, 1, 1)], LABELS, [], SELECTION)
    del summary["relevant"]["auc"], summary["daily"]["auc"]            # ancien format de fichier
    row = comparison_table([summary]).split("\n")[2]
    assert row.count("n/a") == 2 and "| m |" in row                       # pas d'exception, colonnes AUC « n/a »


def test_fingerprint_depends_on_labels_not_on_their_order():
    assert labels_fingerprint({1: "d", 2: "n"}) == labels_fingerprint({2: "n", 1: "d"})
    assert labels_fingerprint({1: "d", 2: "n"}) != labels_fingerprint({1: "r", 2: "n"})


def test_results_computed_with_other_labels_are_flagged_as_not_comparable():
    records = [record(1, True, True, 9, 9), record(3, False, False, 1, 1)]
    fresh = build_summary("gemma", 10, records, LABELS, [], SELECTION)
    old = build_summary("qwen", 10, records, {**LABELS, 1: "r"}, [], SELECTION)          # étiquettes d'avant révision
    legacy = {k: v for k, v in build_summary("legacy", 10, records, LABELS, [], SELECTION).items()
              if k != "labels_fingerprint"}                                          # fichier antérieur à l'empreinte
    table = comparison_table([fresh, old, legacy], LABELS)
    rows = {line.split("|")[1].strip(): line for line in table.split("\n")[2:] if line.startswith("|")}
    assert "⚠" not in rows["gemma"] and "qwen ⚠" in rows and "legacy ⚠" in rows
    assert "non comparable" in table
    assert "⚠" not in comparison_table([fresh], LABELS) and "non comparable" not in comparison_table([fresh], LABELS)
    assert "⚠" not in comparison_table([old])                                         # sans étiquettes de référence : pas de marquage
