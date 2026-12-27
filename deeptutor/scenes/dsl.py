"""Scene DSL 的 Pydantic 模型（唯一契约来源）。

四类场景族（V1，全部为 2D / 文本步骤）：
- ``vector_space``  —— 可拖动向量、点积/投影/夹角
- ``transform_2d``  —— 2×2 矩阵对单位方块与向量的变换
- ``function_graph``—— 含参数滑块的函数图像
- ``proof_steps``   —— 可逐步展开的公式推导

所有模型 ``extra="forbid"`` 且禁止 NaN/Inf，避免 LLM 夹带未知字段或非法数值。
"""

from __future__ import annotations

import math
from typing import Annotated, Literal, Self, Union

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, field_validator, model_validator

from deeptutor.scenes.expression import MAX_EXPRESSION_CHARS, validate_expression

SCENE_SCHEMA_VERSION: Literal["1.0"] = "1.0"
MAX_SCENE_JSON_CHARS = 30_000

SCENE_KINDS: tuple[str, ...] = (
    "vector_space",
    "transform_2d",
    "function_graph",
    "proof_steps",
)

# 常用上限集中声明，校验器与模板共用同一份数值。
MAX_VECTORS = 4
MAX_FUNCTIONS = 3
MAX_PARAMETERS = 2
MAX_PROOF_STEPS = 8
MAX_SHOW_ITEMS = 5

_VECTOR_ID_PATTERN = r"^[A-Za-z][A-Za-z0-9_]{0,11}$"
_PARAM_NAME_PATTERN = r"^[a-z]$"

VectorShow = Literal["coordinates", "sum", "dot", "angle", "projection"]
TransformShow = Literal["grid", "basis", "image"]


class SceneModel(BaseModel):
    """所有场景模型的公共配置：不允许未知字段与 NaN/Inf，去除首尾空白。"""

    model_config = ConfigDict(
        extra="forbid",
        allow_inf_nan=False,
        str_strip_whitespace=True,
    )


class VectorSpec(SceneModel):
    """一个二维向量（坐标限制在 [-10, 10] 的可视化量程内）。"""

    id: str = Field(pattern=_VECTOR_ID_PATTERN)
    label: str = Field(min_length=1, max_length=16)
    x: float = Field(ge=-10, le=10)
    y: float = Field(ge=-10, le=10)


class VectorSpaceScene(SceneModel):
    schema_version: Literal["1.0"] = SCENE_SCHEMA_VERSION
    kind: Literal["vector_space"]
    title: str = Field(min_length=1, max_length=40)
    subtitle: str = Field(default="", max_length=80)
    vectors: list[VectorSpec] = Field(min_length=1, max_length=MAX_VECTORS)
    show: list[VectorShow] = Field(
        default_factory=lambda: ["coordinates", "sum"],
        max_length=MAX_SHOW_ITEMS,
    )

    @field_validator("vectors")
    @classmethod
    def _unique_vector_ids(cls, value: list[VectorSpec]) -> list[VectorSpec]:
        # 向量 id 必须唯一：渲染端与摘要里都按 id 指代向量。
        ids = [item.id for item in value]
        if len(set(ids)) != len(ids):
            raise ValueError("vector ids must be unique")
        return value

    @field_validator("show")
    @classmethod
    def _dedupe_show(cls, value: list[VectorShow]) -> list[VectorShow]:
        # 允许模型重复列出同一展示项，但落库/渲染前去重，保持确定性。
        return list(dict.fromkeys(value))


class Vec2(SceneModel):
    """变换场景里的初始向量。"""

    x: float = Field(ge=-4, le=4)
    y: float = Field(ge=-4, le=4)


class Transform2DScene(SceneModel):
    schema_version: Literal["1.0"] = SCENE_SCHEMA_VERSION
    kind: Literal["transform_2d"]
    title: str = Field(min_length=1, max_length=40)
    subtitle: str = Field(default="", max_length=80)
    # 2×2 矩阵 [[a, b], [c, d]]，列向量约定：[[a,b],[c,d]]·(x,y) = (a·x+b·y, c·x+d·y)
    matrix: list[list[float]]
    vector: Vec2
    show: list[TransformShow] = Field(
        default_factory=lambda: ["grid", "basis"],
        max_length=MAX_SHOW_ITEMS,
    )

    @field_validator("matrix")
    @classmethod
    def _validate_matrix(cls, value: list[list[float]]) -> list[list[float]]:
        if len(value) != 2 or any(len(row) != 2 for row in value):
            raise ValueError("matrix must be a 2x2 array of numbers")
        for row in value:
            for entry in row:
                if not math.isfinite(float(entry)):
                    raise ValueError("matrix entries must be finite")
                if abs(float(entry)) > 3:
                    raise ValueError("matrix entries must be within [-3, 3]")
        return [[float(entry) for entry in row] for row in value]

    @field_validator("show")
    @classmethod
    def _dedupe_show(cls, value: list[TransformShow]) -> list[TransformShow]:
        return list(dict.fromkeys(value))


class FunctionCurve(SceneModel):
    """一条函数曲线：表达式可使用 x 与场景参数名。"""

    id: str = Field(pattern=_VECTOR_ID_PATTERN)
    label: str = Field(default="f", min_length=1, max_length=24)
    expr: str = Field(min_length=1, max_length=MAX_EXPRESSION_CHARS)


class GraphParameter(SceneModel):
    """函数图像的可调参数（渲染为滑块）。"""

    name: str = Field(pattern=_PARAM_NAME_PATTERN)
    label: str = Field(min_length=1, max_length=16)
    value: float
    min: float = Field(ge=-10, le=10)
    max: float = Field(ge=-10, le=10)
    step: float = Field(gt=0, le=5)

    @model_validator(mode="after")
    def _validate_range(self) -> Self:
        if self.name in {"x", "e"}:
            # x 是横轴自变量、e 是自然常数，均不允许被参数覆盖。
            raise ValueError(f"parameter name '{self.name}' is reserved")
        if not (self.min < self.max):
            raise ValueError("parameter min must be smaller than max")
        if not (self.min <= self.value <= self.max):
            raise ValueError("parameter value must be inside [min, max]")
        # 步长不能比整个区间还大，否则滑块只有两端可用。
        if self.step > (self.max - self.min):
            raise ValueError("parameter step must not exceed the value range")
        return self


class FunctionGraphScene(SceneModel):
    schema_version: Literal["1.0"] = SCENE_SCHEMA_VERSION
    kind: Literal["function_graph"]
    title: str = Field(min_length=1, max_length=40)
    subtitle: str = Field(default="", max_length=80)
    functions: list[FunctionCurve] = Field(min_length=1, max_length=MAX_FUNCTIONS)
    # [x_min, x_max]：横轴显示范围（同时是采样定义域）。
    domain: list[float] = Field(min_length=2, max_length=2)
    parameters: list[GraphParameter] = Field(
        default_factory=list,
        max_length=MAX_PARAMETERS,
    )

    @model_validator(mode="after")
    def _validate_semantics(self) -> Self:
        x_min, x_max = (float(self.domain[0]), float(self.domain[1]))
        if not (math.isfinite(x_min) and math.isfinite(x_max)):
            raise ValueError("domain bounds must be finite")
        if x_min < -12 or x_max > 12 or not (x_max - x_min >= 0.5):
            raise ValueError("domain must satisfy -12 <= xmin < xmax <= 12 (span >= 0.5)")
        ids = [curve.id for curve in self.functions]
        if len(set(ids)) != len(ids):
            raise ValueError("function ids must be unique")
        param_names = [param.name for param in self.parameters]
        if len(set(param_names)) != len(param_names):
            raise ValueError("parameter names must be unique")
        variables = {"x", *param_names}
        for curve in self.functions:
            errors = validate_expression(curve.expr, variables)
            if errors:
                raise ValueError(f"function '{curve.id}' expression invalid: {'; '.join(errors)}")
        return self


class ProofStep(SceneModel):
    title: str = Field(min_length=1, max_length=40)
    body: str = Field(min_length=1, max_length=400)


class ProofStepsScene(SceneModel):
    schema_version: Literal["1.0"] = SCENE_SCHEMA_VERSION
    kind: Literal["proof_steps"]
    title: str = Field(min_length=1, max_length=40)
    subtitle: str = Field(default="", max_length=80)
    steps: list[ProofStep] = Field(min_length=2, max_length=MAX_PROOF_STEPS)
    takeaway: str = Field(default="", max_length=200)


SceneDSL = Annotated[
    Union[VectorSpaceScene, Transform2DScene, FunctionGraphScene, ProofStepsScene],
    Field(discriminator="kind"),
]

# 模块级单例：Pydantic 会缓存 discriminator 的 schema，重复构造开销可忽略。
SCENE_ADAPTER: TypeAdapter[SceneDSL] = TypeAdapter(SceneDSL)

__all__ = [
    "FunctionCurve",
    "FunctionGraphScene",
    "GraphParameter",
    "MAX_FUNCTIONS",
    "MAX_PARAMETERS",
    "MAX_PROOF_STEPS",
    "MAX_SCENE_JSON_CHARS",
    "MAX_VECTORS",
    "ProofStep",
    "ProofStepsScene",
    "SCENE_ADAPTER",
    "SCENE_KINDS",
    "SCENE_SCHEMA_VERSION",
    "SceneDSL",
    "SceneModel",
    "Transform2DScene",
    "Vec2",
    "VectorShow",
    "VectorSpaceScene",
    "VectorSpec",
    "TransformShow",
]
