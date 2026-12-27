"""场景（Scene DSL）子包：理工科交互式可视化的受限描述、校验、模板与存储。

本包只产出「数据」——一份带版本的 JSON 场景描述；渲染与交互由前端确定性运行时负责，
后端不生成 HTML/JS/CSS。
"""

from __future__ import annotations

from deeptutor.scenes.dsl import (
    MAX_SCENE_JSON_CHARS,
    SCENE_KINDS,
    SCENE_SCHEMA_VERSION,
    SceneDSL,
)
from deeptutor.scenes.validator import validate_scene_dict

__all__ = [
    "MAX_SCENE_JSON_CHARS",
    "SCENE_KINDS",
    "SCENE_SCHEMA_VERSION",
    "SceneDSL",
    "validate_scene_dict",
]
