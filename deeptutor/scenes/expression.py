"""数学表达式的白名单校验（后端侧，仅做语法/语义静态检查）。

前端有独立的确定性求值器（web/components/interactive-scene/expression.ts），两者共享同一套
语法子集与函数白名单：
- 运算符：+ - * / % **（^ 等价于 **，右结合）
- 常量：pi、e
- 函数：sin、cos、tan、asin、acos、atan、sqrt、abs、exp、ln、log10、floor、ceil、sign、min(2)、max(2)
- 变量：x 与场景声明的参数名

这里绝不求值、不 eval/exec，只做 AST 结构检查，防止模型夹带属性访问/调用/推导式等。
"""

from __future__ import annotations

import ast
import math
from typing import Final

MAX_EXPRESSION_CHARS: Final[int] = 200

# 单参数函数白名单；前端求值器使用同一清单。
SINGLE_ARG_FUNCTIONS: Final[frozenset[str]] = frozenset(
    {
        "sin",
        "cos",
        "tan",
        "asin",
        "acos",
        "atan",
        "sqrt",
        "abs",
        "exp",
        "ln",
        "log10",
        "floor",
        "ceil",
        "sign",
    }
)
# 双参数函数白名单。
TWO_ARG_FUNCTIONS: Final[frozenset[str]] = frozenset({"min", "max"})
ALLOWED_FUNCTIONS: Final[frozenset[str]] = SINGLE_ARG_FUNCTIONS | TWO_ARG_FUNCTIONS
ALLOWED_CONSTANTS: Final[dict[str, float]] = {"pi": math.pi, "e": math.e}

_ALLOWED_BINOPS = (ast.Add, ast.Sub, ast.Mult, ast.Div, ast.Pow, ast.Mod)
_ALLOWED_UNARYOPS = (ast.UAdd, ast.USub)


def validate_expression(expr: object, variables: set[str] | frozenset[str]) -> list[str]:
    """校验表达式是否落在白名单语法子集内。

    Args:
        expr: 待校验的表达式文本（非字符串会直接报错）。
        variables: 该场景上下文中允许出现的变量名集合（如 {"x"} 或 {"x", "a"}）。

    Returns:
        错误信息列表；为空表示通过。
    """
    if not isinstance(expr, str) or not expr.strip():
        return ["expression is empty"]
    if len(expr) > MAX_EXPRESSION_CHARS:
        return [f"expression is too long (max {MAX_EXPRESSION_CHARS} chars)"]
    # 数学写法 ^ 统一按幂处理；Python 的 ** 与前端求值器保持同样的右结合语义。
    normalized = expr.replace("^", "**")
    try:
        tree = ast.parse(normalized, mode="eval")
    except SyntaxError:
        return ["expression has invalid syntax"]

    errors: list[str] = []
    _check_node(tree.body, frozenset(variables), errors)
    return errors


def _check_node(node: ast.AST, variables: frozenset[str], errors: list[str]) -> None:
    """递归检查 AST 节点，只允许白名单内的结构。"""
    if isinstance(node, ast.BinOp):
        if not isinstance(node.op, _ALLOWED_BINOPS):
            errors.append("unsupported operator in expression")
            return
        _check_node(node.left, variables, errors)
        _check_node(node.right, variables, errors)
        return
    if isinstance(node, ast.UnaryOp):
        if not isinstance(node.op, _ALLOWED_UNARYOPS):
            errors.append("unsupported unary operator in expression")
            return
        _check_node(node.operand, variables, errors)
        return
    if isinstance(node, ast.Call):
        if not isinstance(node.func, ast.Name) or node.func.id not in ALLOWED_FUNCTIONS:
            errors.append("only whitelisted math functions may be called")
            return
        func_name = node.func.id
        if node.keywords:
            errors.append("keyword arguments are not supported in expression")
            return
        if func_name in SINGLE_ARG_FUNCTIONS and len(node.args) != 1:
            errors.append(f"function {func_name} takes exactly 1 argument")
            return
        if func_name in TWO_ARG_FUNCTIONS and len(node.args) != 2:
            errors.append(f"function {func_name} takes exactly 2 arguments")
            return
        for arg in node.args:
            _check_node(arg, variables, errors)
        return
    if isinstance(node, ast.Name):
        if node.id in variables or node.id in ALLOWED_CONSTANTS:
            return
        errors.append(f"unknown variable or function: {node.id}")
        return
    if isinstance(node, ast.Constant):
        # 拒绝 bool（Python 中 bool 是 int 子类）、字符串、None 等非数值常量。
        if isinstance(node.value, bool) or not isinstance(node.value, (int, float)):
            errors.append("only numeric literals are allowed")
            return
        if not math.isfinite(float(node.value)):
            errors.append("numeric literal must be finite")
        return
    errors.append(f"unsupported syntax in expression: {type(node).__name__}")
