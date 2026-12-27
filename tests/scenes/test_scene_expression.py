"""表达式白名单校验测试（后端静态校验）。"""

from __future__ import annotations

from deeptutor.scenes.expression import MAX_EXPRESSION_CHARS, validate_expression


def test_accepts_typical_math_expressions() -> None:
    cases = [
        "a*sin(x)",
        "x^2 + 1",
        "sqrt(abs(x))",
        "min(x, 2) + pi",
        "2^-1 * x",
        "-x^2 + 0.5*x - 3",
        "ln(x) + log10(x) + exp(x)",
        "max(a*x, 0) % 2",
    ]
    for expr in cases:
        assert validate_expression(expr, {"x", "a"}) == [], expr


def test_rejects_unknown_variable() -> None:
    errors = validate_expression("b*x + 1", {"x"})
    assert errors and "unknown variable" in errors[0]


def test_rejects_non_whitelisted_function_and_attributes() -> None:
    assert validate_expression("eval(x)", {"x"})
    assert validate_expression("x.__class__", {"x"})
    assert validate_expression("(lambda: 1)()", {"x"})
    assert validate_expression("x[0]", {"x"})


def test_rejects_wrong_arity_and_keyword_arguments() -> None:
    assert validate_expression("min(x)", {"x"})
    assert validate_expression("sin(x, 2)", {"x"})
    assert validate_expression("sin(x=1)", {"x"})


def test_rejects_non_numeric_literals_and_empty() -> None:
    assert validate_expression("'a'", {"x"})
    assert validate_expression("True", {"x"})
    assert validate_expression("   ", {"x"})
    assert validate_expression("", {"x"})


def test_rejects_invalid_syntax_and_overlong_expression() -> None:
    assert validate_expression("x +", {"x"})
    assert validate_expression("x" * (MAX_EXPRESSION_CHARS + 1), {"x"})


def test_rejects_overflowing_numeric_literal() -> None:
    errors = validate_expression("1e400 * x", {"x"})
    assert errors and "finite" in errors[0]


def test_rejects_non_string_input() -> None:
    assert validate_expression(123, {"x"})
