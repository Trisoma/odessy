from __future__ import annotations

import pytest

from odessy.tools.calculator import evaluate_arithmetic_expression


def test_calculator_rejects_division_by_zero_with_value_error():
    with pytest.raises(ValueError, match="divide by zero"):
        evaluate_arithmetic_expression("1 / 0")


def test_calculator_rejects_non_finite_overflow():
    with pytest.raises(ValueError, match="not finite"):
        evaluate_arithmetic_expression("1e308 * 10")


def test_calculator_normalizes_null_byte_parse_error():
    with pytest.raises(ValueError, match="invalid arithmetic syntax"):
        evaluate_arithmetic_expression("1 + \x00")
