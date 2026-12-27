"""场景字典的统一校验入口：任何来源（模板 / LLM）都必须经过这里。"""

from __future__ import annotations

import json
from typing import Any

from pydantic import ValidationError

from deeptutor.scenes.dsl import (
    MAX_SCENE_JSON_CHARS,
    SCENE_ADAPTER,
    SCENE_KINDS,
)


def validate_scene_dict(
    data: Any,
    *,
    expected_kind: str | None = None,
) -> tuple[dict[str, Any] | None, list[str]]:
    """校验原始场景字典并返回归一化后的 JSON 安全字典。

    Args:
        data: 待校验的对象（通常来自 JSON 解析或模板构造）。
        expected_kind: 调用方预期的场景族；不一致时直接拒绝，避免模板/参数串线。

    Returns:
        ``(scene, errors)``：成功时 errors 为空且 scene 为纯 JSON 字典；失败时 scene 为 None。
    """
    if not isinstance(data, dict):
        return None, ["scene must be a JSON object"]

    kind = str(data.get("kind") or "").strip()
    if kind not in SCENE_KINDS:
        return None, [
            f"unsupported scene kind: {kind or '(missing)'}; allowed: {', '.join(SCENE_KINDS)}"
        ]
    if expected_kind is not None and kind != expected_kind:
        return None, [f"scene kind '{kind}' does not match expected kind '{expected_kind}'"]

    try:
        model = SCENE_ADAPTER.validate_python(data)
    except ValidationError as exc:
        return None, _format_errors(exc)

    normalized = model.model_dump(mode="json")
    size = len(json.dumps(normalized, ensure_ascii=False, separators=(",", ":")))
    if size > MAX_SCENE_JSON_CHARS:
        return None, [f"scene JSON too large ({size} chars, limit {MAX_SCENE_JSON_CHARS})"]
    return normalized, []


def _format_errors(exc: ValidationError, limit: int = 8) -> list[str]:
    """把 Pydantic 的错误压成简短可读的条目（供 LLM 修复提示与日志使用）。"""
    messages: list[str] = []
    for err in exc.errors()[:limit]:
        location = ".".join(str(part) for part in err.get("loc", ()))
        message = str(err.get("msg") or "invalid value")
        if message.startswith("Value error, "):
            message = message[len("Value error, ") :]
        messages.append(f"{location}: {message}" if location else message)
    return messages or ["scene validation failed"]
