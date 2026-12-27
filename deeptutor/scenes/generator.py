"""LLM 兜底生成器：当预置模板覆盖不了时，让模型按 Scene DSL 契约产出场景。

流程：构造契约提示 → 一次流式 LLM 调用（带超时）→ 解析 JSON → 统一校验；
校验失败时把错误清单附回提示最多重试 ``MAX_ATTEMPTS`` 次。任何失败都返回可读错误，
不抛异常给工具层。
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
from typing import Any

from deeptutor.scenes.dsl import SCENE_KINDS
from deeptutor.scenes.validator import validate_scene_dict

logger = logging.getLogger(__name__)

GENERATION_TIMEOUT_S = 30.0
MAX_ATTEMPTS = 2
_MAX_RAW_PREVIEW = 500

_SYSTEM_PROMPT = """\
You are a scene-spec generator for an interactive STEM mini-lab inside a chat UI.
You output ONLY one JSON object describing a scene; the frontend renders it with a fixed
deterministic renderer (the user can drag/slide it). You never output HTML, CSS, JavaScript,
SVG code, or Markdown fences.

Hard rules:
- Follow the schema of the requested scene_kind exactly. No extra keys, no missing required keys.
- All title/subtitle/label/step text must be in the requested language.
- Expressions use only: + - * / % ** (or ^), parentheses, numbers, constants pi/e, variables x
  and declared parameter names, and the functions: sin, cos, tan, asin, acos, atan, sqrt, abs,
  exp, ln, log10, floor, ceil, sign, min, max. Functions always need parentheses (sin(x)),
  and multiplication must be explicit (a*x, not ax).
- Keep the scene small and teachable (2-4 vectors, 1-3 curves, 2-6 proof steps).
- Output JSON only, starting with { and ending with }."""

_KIND_CONTRACTS: dict[str, str] = {
    "vector_space": """\
scene_kind = "vector_space"
Schema:
{"schema_version":"1.0","kind":"vector_space","title":"...","subtitle":"...",
 "vectors":[{"id":"a","label":"a","x":3,"y":1},{"id":"b","label":"b","x":4,"y":-2}],
 "show":["coordinates","sum","dot","angle","projection"]}
Rules:
- title 1-40 chars, subtitle 0-80 chars (may be omitted).
- vectors: 1-4 items. id matches [A-Za-z][A-Za-z0-9_]{0,11}, unique. label 1-16 chars.
- x and y must be within [-10, 10]; non-zero vectors are encouraged for angle/projection.
- show: subset of coordinates, sum, dot, angle, projection (only what the lesson needs).""",
    "transform_2d": """\
scene_kind = "transform_2d"
Schema:
{"schema_version":"1.0","kind":"transform_2d","title":"...","subtitle":"...",
 "matrix":[[1.0,0.6],[0.3,1.2]],"vector":{"x":2,"y":1},
 "show":["grid","basis","image"]}
Rules:
- title 1-40 chars, subtitle 0-80 chars.
- matrix is a 2x2 array of numbers, each within [-3, 3]. It maps (x,y) -> (a*x+b*y, c*x+d*y)
  for [[a,b],[c,d]]. Pick entries that produce a visually clear transformation (avoid all zeros).
- vector.x and vector.y within [-4, 4].
- show: subset of grid, basis, image.""",
    "function_graph": """\
scene_kind = "function_graph"
Schema:
{"schema_version":"1.0","kind":"function_graph","title":"...","subtitle":"...",
 "functions":[{"id":"f","label":"f","expr":"a*sin(x)"}],
 "domain":[-6.4,6.4],
 "parameters":[{"name":"a","label":"a","value":1,"min":-2,"max":2,"step":0.1}]}
Rules:
- title 1-40 chars, subtitle 0-80 chars.
- functions: 1-3 items. id matches [A-Za-z][A-Za-z0-9_]{0,11}, unique. label 1-24 chars.
- expr length <= 200, grammar described in the system prompt, variables may only be x and
  declared parameter names.
- domain: [xmin, xmax] with -12 <= xmin < xmax <= 12 and xmax-xmin >= 0.5.
- parameters: 0-2 items, name is one lowercase letter except "x" and "e", min<max,
  min <= value <= max, 0 < step <= (max-min). Use a parameter only if the expression uses it.""",
    "proof_steps": """\
scene_kind = "proof_steps"
Schema:
{"schema_version":"1.0","kind":"proof_steps","title":"...","subtitle":"...",
 "steps":[{"title":"...","body":"..."},{"title":"...","body":"..."}],
 "takeaway":"..."}
Rules:
- title 1-40 chars, subtitle 0-80 chars.
- steps: 2-8 items; each title 1-40 chars and body 1-400 chars.
- body may use inline math in $...$ LaTeX form (e.g. $a^2+b^2=c^2$); no HTML tags.
- takeaway 0-200 chars (optional, may be omitted).""",
}


def _build_prompt(
    *,
    scene_kind: str,
    topic: str,
    intent: str,
    params: dict[str, Any] | None,
    language: str,
) -> str:
    """组装首次生成提示：主题 + 目标 + 已知量 + 该场景族的 Schema 契约。"""
    language_name = "Chinese (zh)" if str(language).lower().startswith("zh") else "English (en)"
    lines = [
        "## Scene family",
        _KIND_CONTRACTS[scene_kind],
        "",
        "## Lesson context",
        f"- Output language: {language_name}",
        f"- Topic / problem: {topic}",
        f"- Learning goal / desired interaction: {intent or '(not specified)'}",
        f"- Known values (may be empty): {json.dumps(params or {}, ensure_ascii=False)}",
        "",
        "Produce one JSON object for this scene now.",
    ]
    return "\n".join(lines)


def _extract_json_object(text: str) -> tuple[dict[str, Any] | None, str | None]:
    """从模型输出里提取第一个 JSON 对象（容忍 ```json 代码围栏与前后说明文字）。"""
    raw = (text or "").strip()
    if not raw:
        return None, "model returned empty output"
    fenced = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", raw, re.DOTALL)
    candidates = [fenced.group(1)] if fenced else []
    start, end = raw.find("{"), raw.rfind("}")
    if start != -1 and end > start:
        candidates.append(raw[start : end + 1])
    for candidate in candidates:
        try:
            parsed = json.loads(candidate)
        except json.JSONDecodeError:
            continue
        if isinstance(parsed, dict):
            return parsed, None
    return None, "model output is not a valid JSON object"


async def _collect_llm_text(*, prompt: str, system_prompt: str) -> str:
    """调用项目的统一 LLM 流式接口并拼接完整文本（测试中会替换此函数）。"""
    # 延迟导入：避免工具注册阶段就加载 LLM 客户端/网络相关模块。
    from deeptutor.services.llm import get_token_limit_kwargs
    from deeptutor.services.llm import stream as llm_stream
    from deeptutor.services.llm.config import get_llm_config

    config = get_llm_config()
    model = getattr(config, "model", "") or ""
    if not model:
        raise RuntimeError("no LLM model configured")

    chunks: list[str] = []
    async for chunk in llm_stream(
        prompt=prompt,
        system_prompt=system_prompt,
        model=model,
        api_key=config.api_key,
        base_url=config.base_url,
        temperature=0.2,
        **get_token_limit_kwargs(model, 1800),
    ):
        chunks.append(str(chunk))
    return "".join(chunks)


async def generate_scene(
    *,
    scene_kind: str,
    topic: str,
    intent: str = "",
    params: dict[str, Any] | None = None,
    language: str = "zh",
) -> tuple[dict[str, Any] | None, str | None]:
    """生成并校验一份场景；返回 ``(scene, error)``。"""
    if scene_kind not in SCENE_KINDS:
        return None, f"unsupported scene kind: {scene_kind}"

    base_prompt = _build_prompt(
        scene_kind=scene_kind,
        topic=topic,
        intent=intent,
        params=params,
        language=language,
    )
    last_errors: list[str] = ["no attempt made"]
    previous_raw = ""

    for attempt in range(MAX_ATTEMPTS):
        prompt = base_prompt
        if attempt > 0:
            # 修复轮：把上一次的校验错误与输出片段交给模型，要求重写完整 JSON。
            error_lines = "\n".join(f"- {item}" for item in last_errors[:6])
            prompt = (
                f"{base_prompt}\n\n## Previous attempt failed validation\n"
                f"Errors:\n{error_lines}\n\n"
                f"Previous output (truncated):\n{previous_raw[:_MAX_RAW_PREVIEW]}\n\n"
                "Fix every listed problem and output the complete corrected JSON object only."
            )
        try:
            raw = await asyncio.wait_for(
                _collect_llm_text(prompt=prompt, system_prompt=_SYSTEM_PROMPT),
                timeout=GENERATION_TIMEOUT_S,
            )
        except (TimeoutError, asyncio.TimeoutError):
            logger.warning(
                "interactive_scene generation timed out after %.1fs", GENERATION_TIMEOUT_S
            )
            return None, "scene generation timed out"
        except Exception as exc:
            # 不把异常细节返回给模型/前端，只写日志。
            logger.warning("interactive_scene generation call failed: %s", type(exc).__name__)
            return None, "scene generation is unavailable (LLM call failed or not configured)"

        previous_raw = str(raw or "")
        data, parse_error = _extract_json_object(previous_raw)
        if parse_error or data is None:
            last_errors = [parse_error or "model output is not a JSON object"]
            continue
        scene, errors = validate_scene_dict(data, expected_kind=scene_kind)
        if scene is not None:
            return scene, None
        last_errors = errors

    return None, "scene did not pass validation after retry: " + "; ".join(last_errors[:3])


__all__ = ["GENERATION_TIMEOUT_S", "MAX_ATTEMPTS", "generate_scene"]
