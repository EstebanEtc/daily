import pytest

from app.benchmark.metrics import auc, best_threshold, confusion, percentile, timing_summary


def test_confusion_and_scores():
    result = confusion([True, True, False, False, True], [True, False, True, False, True])
    assert (result.tp, result.fp, result.fn, result.tn) == (2, 1, 1, 1)
    assert result.precision == pytest.approx(2 / 3) and result.recall == pytest.approx(2 / 3)
    assert result.f1 == pytest.approx(2 / 3)


def test_undefined_scores_are_none_not_zero_division():
    assert confusion([False, False], [False, False]).precision is None     # rien de prédit
    assert confusion([False, False], [False, False]).recall is None        # aucun positif attendu
    assert confusion([False, False], [False, False]).f1 is None
    assert confusion([True, False], [False, False]).f1 is None


def test_length_mismatch_is_an_error():
    with pytest.raises(ValueError):
        confusion([True], [True, False])


def test_best_threshold_prefers_the_most_selective_among_ties():
    threshold, result = best_threshold([True, True, False, False, False], [9, 8, 6, 3, 2], 10)
    assert threshold == 8 and result.f1 == 1.0


def test_best_threshold_without_positives_does_not_crash():
    threshold, result = best_threshold([False, False], [5, 6], 10)
    assert threshold == 10 and result.tp == 0


def test_percentile_and_timing_summary():
    assert percentile([10, 20, 30, 40], 0.5) == 20 and percentile([10, 20, 30, 40], 0.95) == 40
    summary = timing_summary([1000, 2000, 3000])
    assert summary == {"mean": 2000.0, "median": 2000, "p95": 3000, "total": 6000}
    assert timing_summary([])["total"] == 0
    with pytest.raises(ValueError):
        percentile([], 0.5)


def test_auc_measures_ranking_independently_of_threshold_and_base_rate():
    assert auc([True, True, False, False], [9, 8, 3, 2]) == 1.0          # classement parfait
    assert auc([True, True, False, False], [2, 3, 8, 9]) == 0.0          # classement inversé
    assert auc([True, False, True, False], [5, 5, 5, 5]) == 0.5          # scores identiques : hasard
    assert auc([True, False], [5, 5]) == 0.5
    assert auc([True, True, False], [9, 4, 4]) == pytest.approx(0.75)    # (1 + 0,5) / 2
    # même classement avec 2 ou 20 positifs : la proportion de positifs ne change rien
    assert auc([True] * 2 + [False] * 8, [9] * 2 + [1] * 8) == auc([True] * 20 + [False] * 80, [9] * 20 + [1] * 80)


def test_auc_is_undefined_without_both_classes():
    assert auc([True, True], [5, 6]) is None and auc([False], [1]) is None and auc([], []) is None
    with pytest.raises(ValueError):
        auc([True], [1, 2])
