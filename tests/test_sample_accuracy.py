"""Tests for the cluster-bootstrap confidence interval. Made-up counts."""

from src.sample_accuracy import ratio_ci


def test_ci_is_degenerate_when_every_company_is_identical():
    counts = {f"C{i}": [10, 9, 9, 9] for i in range(20)}   # applicable, selected, correct, verified
    point, low, high = ratio_ci(counts, 1, 0, n_bootstrap=500)
    assert point == 0.9 and low == 0.9 and high == 0.9


def test_ci_contains_point_and_widens_with_company_differences():
    counts = {"A": [10, 10, 10, 10], "B": [10, 2, 2, 2], "C": [10, 8, 8, 8], "D": [10, 6, 6, 6]}
    point, low, high = ratio_ci(counts, 1, 0, n_bootstrap=2000)
    assert point == 26 / 40
    assert low < point < high
    assert high - low > 0.2


def test_ci_is_reproducible_with_a_seed():
    counts = {"A": [10, 9, 9, 9], "B": [10, 7, 7, 7], "C": [10, 10, 10, 10]}
    assert ratio_ci(counts, 1, 0, n_bootstrap=300, seed=1) == ratio_ci(counts, 1, 0, n_bootstrap=300, seed=1)
