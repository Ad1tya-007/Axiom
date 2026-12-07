import json

import pytest

from app.domain.budgets import ErrorClass, classify_error
from app.tools.calculate import CalculatorError, calculate


def test_parenthesized_product_is_fourteen() -> None:
    assert calculate("2*(3+4)")["result"] == 14


def test_successful_result_is_stable() -> None:
    first = calculate("2*(3+4)")
    second = calculate("2*(3+4)")
    assert first == second
    assert json.dumps(first, sort_keys=True) == json.dumps(second, sort_keys=True)
    assert first == {
        "result": 14,
        "expression": "2*(3+4)",
        "provider": "calculator",
    }


@pytest.mark.parametrize(
    "expression",
    ["__import__('os')", "open('/etc/passwd')", "sqrt(-1)", "2**100"],
)
def test_rejected_expressions_are_permanent(expression: str) -> None:
    with pytest.raises(CalculatorError) as raised:
        calculate(expression)
    assert raised.value.error_class is ErrorClass.PERMANENT
    assert classify_error(raised.value) is ErrorClass.PERMANENT


def test_operation_schema_and_divide_by_zero() -> None:
    assert calculate({"op": "add", "args": [2, 3]})["result"] == 5
    assert calculate("sqrt(4)")["result"] == 2
    with pytest.raises(CalculatorError) as raised:
        calculate("1/0")
    assert raised.value.error_class is ErrorClass.PERMANENT
