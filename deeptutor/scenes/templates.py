"""预置场景模板（模板优先路径：命中模板时无需额外 LLM 调用）。

每个模板对应一个场景族，只暴露少量可覆盖参数；生成结果与 LLM 路径一样要过
:func:`deeptutor.scenes.validator.validate_scene_dict`，绝不绕过校验。
"""

from __future__ import annotations

import json
import math
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from deeptutor.scenes.expression import MAX_EXPRESSION_CHARS, validate_expression
from deeptutor.scenes.validator import validate_scene_dict

# 解析后的模板参数上限：模板只需要少量数值/表达式，超长字符串一律拒绝。
MAX_PARAMS_JSON_CHARS = 1000

SceneBuilder = Callable[[dict[str, Any], str], dict[str, Any]]


class TemplateParamError(ValueError):
    """模板参数不合法（消息可直接展示给模型）。"""


@dataclass(frozen=True)
class SceneTemplate:
    id: str
    scene_kind: str
    builder: SceneBuilder


def _is_zh(language: str) -> bool:
    return str(language or "").lower().startswith("zh")


def parse_params_json(raw: Any) -> tuple[dict[str, Any] | None, str | None]:
    """把模型传入的模板参数（JSON 字符串或字典）解析为字典。"""
    if raw is None:
        return {}, None
    if isinstance(raw, dict):
        params = raw
    elif isinstance(raw, str):
        text = raw.strip()
        if not text:
            return {}, None
        if len(text) > MAX_PARAMS_JSON_CHARS:
            return None, f"params_json is too long (max {MAX_PARAMS_JSON_CHARS} chars)"
        try:
            parsed = json.loads(text)
        except json.JSONDecodeError:
            return None, "params_json is not valid JSON"
        if not isinstance(parsed, dict):
            return None, "params_json must decode to a JSON object"
        params = parsed
    else:
        return None, "params_json must be a JSON object or JSON string"
    return params, None


def _reject_unknown_keys(params: dict[str, Any], allowed: set[str]) -> None:
    unknown = sorted(set(params) - allowed)
    if unknown:
        raise TemplateParamError(
            f"unknown template parameter(s): {', '.join(unknown)}; allowed: {', '.join(sorted(allowed)) or '(none)'}"
        )


def _as_number(value: Any, name: str, *, lower: float, upper: float) -> float:
    # bool 是 int 子类，必须显式排除，避免 True 被当成 1。
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise TemplateParamError(f"parameter '{name}' must be a number")
    number = float(value)
    if not math.isfinite(number) or number < lower or number > upper:
        raise TemplateParamError(f"parameter '{name}' must be within [{lower}, {upper}]")
    return round(number, 4)


def _as_pair(value: Any, name: str, *, limit: float) -> tuple[float, float]:
    if not isinstance(value, (list, tuple)) or len(value) != 2:
        raise TemplateParamError(f"parameter '{name}' must be a [x, y] pair")
    point = (
        _as_number(value[0], f"{name}[0]", lower=-limit, upper=limit),
        _as_number(value[1], f"{name}[1]", lower=-limit, upper=limit),
    )
    return point


def _fmt_pair(pair: tuple[float, float]) -> str:
    return f"({pair[0]:g}, {pair[1]:g})"


# ---------------------------------------------------------------------------
# 模板 1：向量投影与夹角
# ---------------------------------------------------------------------------
def _build_vector_projection(params: dict[str, Any], language: str) -> dict[str, Any]:
    _reject_unknown_keys(params, {"a", "b", "show"})
    a = _as_pair(params.get("a", [3.0, 1.0]), "a", limit=10)
    b = _as_pair(params.get("b", [4.0, -2.0]), "b", limit=10)
    if a == (0.0, 0.0) or b == (0.0, 0.0):
        raise TemplateParamError("vectors a and b must be non-zero")
    allowed_show = {"coordinates", "sum", "dot", "angle", "projection"}
    show = params.get("show", ["coordinates", "projection", "dot", "angle"])
    if not isinstance(show, list) or not show or any(item not in allowed_show for item in show):
        raise TemplateParamError(
            "parameter 'show' must be a non-empty subset of: " + ", ".join(sorted(allowed_show))
        )
    if _is_zh(language):
        title = "向量的投影与夹角"
        subtitle = (
            f"拖动 a、b 的端点，观察 b 在 a 上的投影与夹角变化 · a={_fmt_pair(a)}，b={_fmt_pair(b)}"
        )
    else:
        title = "Vector projection and angle"
        subtitle = f"Drag a and b to watch the projection of b onto a and the angle change · a={_fmt_pair(a)}, b={_fmt_pair(b)}"
    return {
        "schema_version": "1.0",
        "kind": "vector_space",
        "title": title[:40],
        "subtitle": subtitle[:80],
        "vectors": [
            {"id": "a", "label": "a", "x": a[0], "y": a[1]},
            {"id": "b", "label": "b", "x": b[0], "y": b[1]},
        ],
        "show": list(dict.fromkeys(show)),
    }


# ---------------------------------------------------------------------------
# 模板 2：2×2 矩阵变换
# ---------------------------------------------------------------------------
def _build_matrix_transform(params: dict[str, Any], language: str) -> dict[str, Any]:
    _reject_unknown_keys(params, {"matrix", "vector"})
    raw_matrix = params.get("matrix", [[1.0, 0.6], [0.3, 1.2]])
    if not isinstance(raw_matrix, (list, tuple)) or len(raw_matrix) != 2:
        raise TemplateParamError("parameter 'matrix' must be a 2x2 array")
    matrix: list[list[float]] = []
    for row_index, row in enumerate(raw_matrix):
        if not isinstance(row, (list, tuple)) or len(row) != 2:
            raise TemplateParamError("parameter 'matrix' must be a 2x2 array")
        matrix.append(
            [
                _as_number(row[0], f"matrix[{row_index}][0]", lower=-3, upper=3),
                _as_number(row[1], f"matrix[{row_index}][1]", lower=-3, upper=3),
            ]
        )
    vector = _as_pair(params.get("vector", [2.0, 1.0]), "vector", limit=4)
    if _is_zh(language):
        title = "矩阵变换：单位方块去哪了"
        subtitle = "拖动 a、b、c、d 四个滑块，观察单位方块与向量如何随矩阵一起变形"
    else:
        title = "Matrix transform: where does the unit square go?"
        subtitle = (
            "Drag the four matrix sliders a, b, c, d to see the unit square and vector deform"
        )
    return {
        "schema_version": "1.0",
        "kind": "transform_2d",
        "title": title[:40],
        "subtitle": subtitle[:80],
        "matrix": matrix,
        "vector": {"x": vector[0], "y": vector[1]},
        "show": ["grid", "basis", "image"],
    }


# ---------------------------------------------------------------------------
# 模板 3：带参数的函数图像
# ---------------------------------------------------------------------------
def _build_function_param(params: dict[str, Any], language: str) -> dict[str, Any]:
    _reject_unknown_keys(params, {"expr", "a"})
    expr = params.get("expr", "a*sin(x)")
    if not isinstance(expr, str) or len(expr) > MAX_EXPRESSION_CHARS:
        raise TemplateParamError(
            f"parameter 'expr' must be a string up to {MAX_EXPRESSION_CHARS} chars"
        )
    expr = expr.strip()
    expression_errors = validate_expression(expr, {"x", "a"})
    if expression_errors:
        raise TemplateParamError("invalid 'expr': " + "; ".join(expression_errors))
    a_value = _as_number(params.get("a", 1.0), "a", lower=-2, upper=2)
    if _is_zh(language):
        title = "参数 a 如何改变函数图像"
        subtitle = "拖动滑块改变 a，观察曲线的振幅/形状如何随参数即时变化 · y = " + expr
    else:
        title = "How parameter a reshapes the graph"
        subtitle = "Drag the slider to change a and watch the curve respond instantly · y = " + expr
    return {
        "schema_version": "1.0",
        "kind": "function_graph",
        "title": title[:40],
        "subtitle": subtitle[:80],
        "functions": [{"id": "f", "label": "f", "expr": expr}],
        "domain": [-6.4, 6.4],
        "parameters": [
            {
                "name": "a",
                "label": "a",
                "value": a_value,
                "min": -2,
                "max": 2,
                "step": 0.1,
            }
        ],
    }


# ---------------------------------------------------------------------------
# 模板 4：勾股定理推导步骤
# ---------------------------------------------------------------------------
def _build_proof_pythagoras(params: dict[str, Any], language: str) -> dict[str, Any]:
    _reject_unknown_keys(params, set())
    if _is_zh(language):
        title = "勾股定理：从边长到平方"
        subtitle = "逐步展开推导，理解两条直角边与斜边的关系"
        steps = [
            {
                "title": "设定直角三角形",
                "body": "在直角三角形 $ABC$ 中，设两条直角边分别为 $a=3$、$b=4$，斜边为 $c$。",
            },
            {
                "title": "写出定理",
                "body": "勾股定理指出：直角三角形两条直角边的平方和等于斜边的平方，即 $a^2+b^2=c^2$。",
            },
            {
                "title": "代入数值",
                "body": "将 $a=3$、$b=4$ 代入：$c^2 = 3^2 + 4^2 = 9 + 16 = 25$。",
            },
            {
                "title": "开方得到斜边",
                "body": "因为边长取正值，所以 $c=\\sqrt{25}=5$。",
            },
        ]
        takeaway = "两条直角边长的平方和等于斜边长的平方。"
    else:
        title = "Pythagorean theorem: from sides to squares"
        subtitle = "Reveal the derivation step by step to see how the legs relate to the hypotenuse"
        steps = [
            {
                "title": "Set up the right triangle",
                "body": "In right triangle $ABC$, let the legs be $a=3$ and $b=4$, and the hypotenuse be $c$.",
            },
            {
                "title": "State the theorem",
                "body": "The Pythagorean theorem states $a^2+b^2=c^2$ for a right triangle.",
            },
            {
                "title": "Substitute the values",
                "body": "Substituting $a=3$, $b=4$: $c^2 = 3^2 + 4^2 = 9 + 16 = 25$.",
            },
            {
                "title": "Take the positive root",
                "body": "Since lengths are positive, $c=\\sqrt{25}=5$.",
            },
        ]
        takeaway = "The sum of the squares of the two legs equals the square of the hypotenuse."
    return {
        "schema_version": "1.0",
        "kind": "proof_steps",
        "title": title[:40],
        "subtitle": subtitle[:80],
        "steps": steps,
        "takeaway": takeaway[:200],
    }


TEMPLATES: dict[str, SceneTemplate] = {
    template.id: template
    for template in (
        SceneTemplate(
            id="vector_projection",
            scene_kind="vector_space",
            builder=_build_vector_projection,
        ),
        SceneTemplate(
            id="matrix_transform",
            scene_kind="transform_2d",
            builder=_build_matrix_transform,
        ),
        SceneTemplate(
            id="function_param",
            scene_kind="function_graph",
            builder=_build_function_param,
        ),
        SceneTemplate(
            id="proof_pythagoras",
            scene_kind="proof_steps",
            builder=_build_proof_pythagoras,
        ),
    )
}

TEMPLATE_IDS: tuple[str, ...] = tuple(TEMPLATES.keys())


def build_from_template(
    template_id: str,
    params: dict[str, Any],
    language: str,
) -> tuple[dict[str, Any] | None, list[str]]:
    """按模板 id 构造并校验场景；返回 ``(scene, errors)``。"""
    spec = TEMPLATES.get(str(template_id or "").strip())
    if spec is None:
        return None, [f"unknown template: {template_id}; allowed: {', '.join(TEMPLATE_IDS)}"]
    try:
        raw_scene = spec.builder(params, language)
    except TemplateParamError as exc:
        return None, [str(exc)]
    except Exception as exc:  # 模板自身异常不外泄细节，只记日志由调用方处理
        return None, [f"template '{spec.id}' failed to build scene ({type(exc).__name__})"]
    return validate_scene_dict(raw_scene, expected_kind=spec.scene_kind)


__all__ = [
    "MAX_PARAMS_JSON_CHARS",
    "SceneTemplate",
    "TEMPLATES",
    "TEMPLATE_IDS",
    "TemplateParamError",
    "build_from_template",
    "parse_params_json",
]
