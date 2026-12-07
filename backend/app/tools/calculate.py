"""A restricted calculator. It never calls eval, a shell, or Python builtins."""

from __future__ import annotations

import ast
import math
from collections.abc import Mapping
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FuturesTimeout
from typing import Literal

from app.domain.budgets import ErrorClass

_TIMEOUT_SECONDS = 1.0
_MAX_ABS_RESULT = 10**12
_OPS = {
    "add": lambda left, right: left + right,
    "sub": lambda left, right: left - right,
    "mul": lambda left, right: left * right,
    "div": lambda left, right: left / right,
}


class CalculatorError(Exception):
    def __init__(self, message: str, error_class: ErrorClass = ErrorClass.PERMANENT) -> None:
        self.error_class = error_class
        super().__init__(message)


def calculate(expression: str | Mapping[str, object]) -> dict[str, object]:
    """Evaluate a string expression or a small operation object."""

    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(_calculate, expression)
        try:
            return future.result(timeout=_TIMEOUT_SECONDS)
        except FuturesTimeout as exc:
            raise CalculatorError("calculator timed out", ErrorClass.TRANSIENT) from exc
        except CalculatorError:
            raise
        except Exception as exc:
            raise CalculatorError(str(exc), ErrorClass.PERMANENT) from exc


def _calculate(expression: str | Mapping[str, object]) -> dict[str, object]:
    if isinstance(expression, str):
        result = _evaluate_ast(expression)
        rendered = expression
    else:
        result, rendered = _evaluate_operation(expression)
    return {"result": _stable_number(result), "expression": rendered, "provider": "calculator"}


def _evaluate_operation(operation: Mapping[str, object]) -> tuple[float | int, str]:
    op = operation.get("op")
    args = operation.get("args")
    if not isinstance(args, list) or any(isinstance(item, bool) or not isinstance(item, (int, float)) for item in args):
        raise CalculatorError("operation args must be numbers")
    numbers = [item for item in args if isinstance(item, (int, float))]
    rendered_args = ", ".join(str(number) for number in numbers)
    if op == "sqrt":
        if len(numbers) != 1:
            raise CalculatorError("sqrt accepts one number")
        value = _sqrt(numbers[0])
        return value, f"sqrt({rendered_args})"
    if op in _OPS:
        if len(numbers) != 2:
            raise CalculatorError(f"{op} accepts two numbers")
        value = _binary(op, numbers[0], numbers[1])
        return value, f"{op}({rendered_args})"
    if op == "pow":
        if len(numbers) != 2:
            raise CalculatorError("pow accepts two numbers")
        value = _power(numbers[0], numbers[1])
        return value, f"pow({rendered_args})"
    raise CalculatorError("unsupported operation")


def _evaluate_ast(expression: str) -> float | int:
    try:
        tree = ast.parse(expression, mode="eval")
    except SyntaxError as exc:
        raise CalculatorError("expression is not allowed") from exc
    return _visit(tree.body)


def _visit(node: ast.AST) -> float | int:
    if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)) and not isinstance(node.value, bool):
        return node.value
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub):
        return -_visit(node.operand)
    if isinstance(node, ast.BinOp):
        return _binary_node(node)
    if isinstance(node, ast.Call):
        return _call(node)
    raise CalculatorError("expression is not allowed")


def _binary_node(node: ast.BinOp) -> float | int:
    left = _visit(node.left)
    right = _visit(node.right)
    if isinstance(node.op, ast.Add):
        return _binary("add", left, right)
    if isinstance(node.op, ast.Sub):
        return _binary("sub", left, right)
    if isinstance(node.op, ast.Mult):
        return _binary("mul", left, right)
    if isinstance(node.op, ast.Div):
        return _binary("div", left, right)
    if isinstance(node.op, ast.Pow):
        return _power(left, right)
    raise CalculatorError("expression is not allowed")


def _call(node: ast.Call) -> float | int:
    if not isinstance(node.func, ast.Name) or node.func.id != "sqrt" or node.keywords or len(node.args) != 1:
        raise CalculatorError("expression is not allowed")
    return _sqrt(_visit(node.args[0]))


def _binary(op: str, left: float | int, right: float | int) -> float | int:
    try:
        value = _OPS[op](left, right)
    except ZeroDivisionError as exc:
        raise CalculatorError("divide by zero", ErrorClass.PERMANENT) from exc
    return _check_overflow(value)


def _power(base: float | int, exponent: float | int) -> float | int:
    if isinstance(exponent, bool) or not isinstance(exponent, int) or isinstance(exponent, bool):
        raise CalculatorError("exponent is not allowed", ErrorClass.PERMANENT)
    if exponent < 0 or exponent > 6:
        raise CalculatorError("exponent is not allowed", ErrorClass.PERMANENT)
    return _check_overflow(base**exponent)


def _sqrt(value: float | int) -> float:
    if value < 0:
        raise CalculatorError("sqrt of a negative number", ErrorClass.PERMANENT)
    return _check_overflow(math.sqrt(value))


def _check_overflow(value: float | int) -> float | int:
    if isinstance(value, float) and not math.isfinite(value):
        raise CalculatorError("overflow", ErrorClass.PERMANENT)
    if abs(value) > _MAX_ABS_RESULT:
        raise CalculatorError("overflow", ErrorClass.PERMANENT)
    return value


def _stable_number(value: float | int) -> int | float:
    if isinstance(value, float) and value.is_integer():
        return int(value)
    return value


Operation = Literal["add", "sub", "mul", "div", "pow", "sqrt"]
