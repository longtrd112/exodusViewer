"""Tests for pure helper functions (no Qt, no VTK)."""
from __future__ import annotations

import numpy as np

from ..src.viewer import _get_finite_range


def test_finite_range_normal():
    lo, hi = _get_finite_range(np.array([1.0, 5.0, 3.0]))
    assert lo == 1.0
    assert hi == 5.0


def test_finite_range_ignores_nan_inf():
    arr = np.array([1.0, np.nan, 4.0, np.inf, -np.inf])
    lo, hi = _get_finite_range(arr)
    assert lo == 1.0
    assert hi == 4.0


def test_finite_range_all_nan_returns_unit():
    arr = np.array([np.nan, np.nan])
    assert _get_finite_range(arr) == (0.0, 1.0)


def test_finite_range_empty_returns_unit():
    assert _get_finite_range(np.array([])) == (0.0, 1.0)


def test_finite_range_constant_positive_is_nonzero_width():
    lo, hi = _get_finite_range(np.array([5.0, 5.0, 5.0]))
    assert lo < hi  # must not be zero-width
    assert lo == 5.0


def test_finite_range_constant_negative_is_ordered():
    # Regression: lower must stay below upper for negative constants.
    lo, hi = _get_finite_range(np.array([-5.0, -5.0]))
    assert lo < hi
    assert lo == -5.0


def test_finite_range_constant_zero_is_nonzero_width():
    lo, hi = _get_finite_range(np.array([0.0, 0.0]))
    assert lo < hi


def test_finite_range_multicomponent_uses_magnitude():
    # rows are vectors; range should be over their magnitudes
    arr = np.array([[3.0, 4.0], [0.0, 0.0]])  # magnitudes 5 and 0
    lo, hi = _get_finite_range(arr)
    assert lo == 0.0
    assert hi == 5.0
