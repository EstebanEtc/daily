import pytest

from app.benchmark.sample import batch_files, load_all_labels, load_all_samples, save_label, save_sample, select_sample
from app.selection.calibration import (
    daily_volume, propose_importance_threshold, recommend_importance_threshold, recommend_relevance_threshold,
    recommend_threshold, score_distribution, threshold_table, volume_ceiling_threshold,
)
from test_benchmark_sample import NOW, add_source, article_in


def test_score_distribution_counts_every_score_and_clamps_out_of_range():
    assert score_distribution([0, 3, 3, 9, 10, 12, -1]) == [2, 0, 0, 2, 0, 0, 0, 0, 0, 1, 2]
    assert score_distribution([], 3) == [0, 0, 0, 0]


def test_threshold_table_has_precision_recall_and_selected_count():
    gold = [True, True, False, False, False]
    scores = [9, 7, 6, 3, 1]
    rows = {row.threshold: row for row in threshold_table(gold, scores)}
    assert (rows[7].selected, rows[7].precision, rows[7].recall, rows[7].f1) == (2, 1.0, 1.0, 1.0)
    assert (rows[6].selected, rows[6].precision) == (3, pytest.approx(2 / 3))
    assert (rows[10].selected, rows[10].precision, rows[10].recall) == (0, None, 0.0)       # rien d'atteint : précision indéfinie
    assert len(rows) == 10


def test_recommendation_is_the_middle_of_the_plateau_of_best_f1_not_its_edge():
    # seuils 3 à 9 donnent tous un classement parfait : le bord (9) est fragile, le milieu est robuste
    gold, scores = [True] * 5 + [False] * 5, [9, 9, 8, 9, 9, 1, 2, 2, 1, 2]
    assert recommend_threshold(gold, scores) == 6
    assert recommend_relevance_threshold([True, True, False, False], [9, 8, 6, 2]) == 8      # plateau {7, 8} : milieu haut
    assert recommend_threshold([True, False, True, False], [8, 7, 6, 5]) is not None
    assert recommend_threshold([True, True], [9, 8]) is None and recommend_threshold([False, False], [1, 2]) is None


def test_daily_volume_is_an_average_per_day():
    by_day = {"2026-11-20": [9, 8, 7, 3], "2026-11-21": [9, 2]}
    assert daily_volume(by_day, 8) == pytest.approx(1.5) and daily_volume(by_day, 1) == 3.0
    assert daily_volume({}, 5) == 0.0


def test_volume_ceiling_threshold_is_the_loosest_one_that_respects_the_ceiling():
    by_day = {"d1": [9, 8, 7, 3], "d2": [9, 2]}
    assert volume_ceiling_threshold(by_day, 2) == recommend_importance_threshold(by_day, 2) == 4      # 3/jour au seuil 3, 2/jour au seuil 4
    assert volume_ceiling_threshold(by_day, 100) == 1                                                 # plafond très large : tout passerait
    assert volume_ceiling_threshold({"d": [10, 10, 10]}, 1) == 10                                     # plafond inatteignable : seuil maximal
    assert volume_ceiling_threshold({}, 12) == 1


def test_the_volume_is_a_ceiling_never_a_target_so_the_proposal_never_goes_below_quality():
    """Régression : avec un flux modeste, le plafond de volume seul recommandait « importance ≥ 1 » (tout dans DAILY)."""
    assert propose_importance_threshold(volume_threshold=1, quality_threshold=8, current=8) == 8      # la qualité empêche d'abaisser
    assert propose_importance_threshold(volume_threshold=1, quality_threshold=None, current=8) == 8   # sans étiquettes : on garde le seuil actuel
    assert propose_importance_threshold(volume_threshold=9, quality_threshold=7, current=8) == 9      # flux trop abondant : le plafond relève le seuil
    assert propose_importance_threshold(volume_threshold=4, quality_threshold=6, current=8) == 6


def test_label_batches_are_separate_files_and_merge_for_calibration(tmp_path):
    assert [p.name for p in batch_files(tmp_path, 1)] == ["sample.json", "labels.json"]      # noms historiques conservés
    assert [p.name for p in batch_files(tmp_path, 2)] == ["sample_b2.json", "labels_b2.json"]
    with pytest.raises(ValueError):
        batch_files(tmp_path, 0)
    save_sample(batch_files(tmp_path, 1)[0], [1, 2])
    save_sample(batch_files(tmp_path, 2)[0], [3, 4])
    save_label(batch_files(tmp_path, 1)[1], 1, "d")
    save_label(batch_files(tmp_path, 2)[1], 3, "n")
    assert load_all_labels(tmp_path) == {1: "d", 3: "n"} and load_all_samples(tmp_path) == {1, 2, 3, 4}
    assert load_all_labels(tmp_path / "vide") == {} and load_all_samples(tmp_path / "vide") == set()


def test_a_new_batch_never_reuses_articles_of_a_previous_one(db):
    source = add_source(db, "A")
    ids = [article_in(db, source, f"a{i}") for i in range(10)]
    first = select_sample(db, 6, 14, now=NOW)
    second = select_sample(db, 6, 14, now=NOW, exclude=set(first))
    assert not set(first) & set(second) and len(second) == 4                                # seulement ce qui reste
    assert set(first) | set(second) == set(ids)
