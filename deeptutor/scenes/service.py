"""``interactive_scene`` 工具的业务逻辑（与内置工具壳分离，方便单测）。

两条路径：
1. 模板优先：命中 ``template`` → 只做参数校验与场景构造，不再调用 LLM；
2. LLM 兜底：未给模板 → 生成器按场景族契约产出 DSL，校验/修复后返回。

无论哪条路径都必须过 :func:`deeptutor.scenes.validator.validate_scene_dict`。
返回给模型的是短摘要（``ToolResult.content``），给前端的是场景元数据
（``ToolResult.metadata["interactive_scene"]``）。任何失败都返回 ``success=False``，
不抛异常、不阻断 agentic loop。
"""

from __future__ import annotations

import logging
from typing import Any

from deeptutor.core.tool_protocol import ToolResult
from deeptutor.scenes import generator, store
from deeptutor.scenes.dsl import SCENE_KINDS
from deeptutor.scenes.templates import (
    TEMPLATE_IDS,
    TEMPLATES,
    build_from_template,
    parse_params_json,
)

logger = logging.getLogger(__name__)

MAX_TOPIC_CHARS = 300
MAX_INTENT_CHARS = 300

_VECTOR_SHOW_LABELS_ZH = {
    "coordinates": "坐标",
    "sum": "和向量",
    "dot": "点积",
    "angle": "夹角",
    "projection": "投影",
}

_VECTOR_SHOW_LABELS_EN = {
    "coordinates": "coordinates",
    "sum": "sum vector",
    "dot": "dot product",
    "angle": "angle",
    "projection": "projection",
}


def _failure(message: str) -> ToolResult:
    """构造协议内的失败结果：模型能读到可执行建议，日志侧不再抛异常。"""
    return ToolResult(content=message, success=False, metadata={"error": message[:400]})


def _normalize_language(raw: Any) -> str:
    """只区分 zh / en 两类输出语言；无值时默认中文（与产品默认界面一致）。"""
    text = str(raw or "").strip().lower()
    if not text:
        return "zh"
    return "zh" if text.startswith("zh") else "en"


def _summary_for(scene: dict[str, Any], scene_id: str, language: str) -> str:
    """构造给主 LLM 的短摘要：只讲场景 id、类型与可用交互，不泄漏 DSL 细节。"""
    kind = str(scene.get("kind") or "")
    title = str(scene.get("title") or "")
    if language == "zh":
        head = f"已生成交互场景《{title}》（scene_id={scene_id}，类型={kind}）。"
        if kind == "vector_space":
            labels = "、".join(str(v.get("label") or v.get("id")) for v in scene.get("vectors", []))
            shows = "、".join(
                _VECTOR_SHOW_LABELS_ZH.get(str(item), str(item)) for item in scene.get("show", [])
            )
            detail = f"用户可拖动向量 {labels} 的端点；画面实时显示：{shows}。"
        elif kind == "transform_2d":
            detail = "用户可拖动 a、b、c、d 四个滑块调整 2×2 矩阵；画面实时显示单位方块、基向量与向量的像。"
        elif kind == "function_graph":
            params = "、".join(
                str(p.get("label") or p.get("name")) for p in scene.get("parameters", [])
            )
            if params:
                detail = f"用户可拖动参数 {params} 的滑块改变函数图像，鼠标移到图上可读取函数值。"
            else:
                detail = "画面展示函数曲线，鼠标移到图上可读取函数值。"
        elif kind == "proof_steps":
            detail = f"用户可点击“下一步”逐步展开 {len(scene.get('steps', []))} 步推导。"
        else:
            detail = ""
        return (
            head
            + detail
            + "请用 1–2 句话引导用户操作并点明要观察的结论；不要在回复中输出坐标、JSON 或代码。"
        )

    head = f'Interactive scene "{title}" is now rendered (scene_id={scene_id}, kind={kind}). '
    if kind == "vector_space":
        labels = ", ".join(str(v.get("label") or v.get("id")) for v in scene.get("vectors", []))
        shows = ", ".join(
            _VECTOR_SHOW_LABELS_EN.get(str(item), str(item)) for item in scene.get("show", [])
        )
        detail = f"The user can drag the endpoints of vectors {labels}; the canvas shows: {shows}. "
    elif kind == "transform_2d":
        detail = (
            "The user can drag the a, b, c, d sliders to change the 2x2 matrix; the canvas shows "
            "the unit square, basis vectors and image vector in real time. "
        )
    elif kind == "function_graph":
        params = ", ".join(
            str(p.get("label") or p.get("name")) for p in scene.get("parameters", [])
        )
        if params:
            detail = f"The user can drag the {params} slider(s) to reshape the curve and hover to read values. "
        else:
            detail = "The graph shows the curve and hovering reads function values. "
    elif kind == "proof_steps":
        detail = f"The user can click Next to reveal the {len(scene.get('steps', []))} derivation steps. "
    else:
        detail = ""
    return (
        head
        + detail
        + "Guide the user to try it in 1-2 sentences and state what to observe; do not print coordinates, JSON or code."
    )


async def execute_interactive_scene(kwargs: dict[str, Any]) -> ToolResult:
    """执行一次 ``interactive_scene`` 调用，永远返回 ``ToolResult``。"""
    # ---- 1. 参数归一与基础校验（模型参数不可信） --------------------------
    topic = str(kwargs.get("topic") or "").strip()[:MAX_TOPIC_CHARS]
    if not topic:
        return _failure(
            "interactive_scene failed: 'topic' is required and must be non-empty. "
            "Fall back to a plain-text explanation."
        )
    intent = str(kwargs.get("intent") or "").strip()[:MAX_INTENT_CHARS]
    scene_kind = str(kwargs.get("scene_kind") or "").strip()
    if scene_kind not in SCENE_KINDS:
        return _failure(
            f"interactive_scene failed: unsupported scene_kind '{scene_kind or '(missing)'}'. "
            f"Allowed: {', '.join(SCENE_KINDS)}. Fall back to a plain-text explanation."
        )

    language = _normalize_language(kwargs.get("language"))
    params, params_error = parse_params_json(kwargs.get("params_json"))
    if params_error or params is None:
        return _failure(
            f"interactive_scene failed: {params_error or 'invalid params_json'}. "
            'Pass params_json as a small JSON object string, e.g. {"a":[3,1]}.'
        )

    # ---- 2. 模板优先 / LLM 兜底 -----------------------------------------
    template_id = str(kwargs.get("template") or "").strip()
    if template_id:
        if template_id not in TEMPLATES:
            return _failure(
                f"interactive_scene failed: unknown template '{template_id}'. "
                f"Allowed templates: {', '.join(TEMPLATE_IDS)}."
            )
        spec = TEMPLATES[template_id]
        if spec.scene_kind != scene_kind:
            return _failure(
                f"interactive_scene failed: template '{template_id}' builds a '{spec.scene_kind}' scene, "
                f"but scene_kind='{scene_kind}' was requested. Call again with "
                f"scene_kind='{spec.scene_kind}', or omit template to generate a custom scene."
            )
        scene, errors = build_from_template(template_id, params, language)
        if scene is None:
            return _failure(
                "interactive_scene failed: invalid template parameters: "
                + "; ".join(errors)
                + ". Fix params_json and retry, or fall back to a plain-text explanation."
            )
    else:
        try:
            scene, generation_error = await generator.generate_scene(
                scene_kind=scene_kind,
                topic=topic,
                intent=intent,
                params=params,
                language=language,
            )
        except Exception as exc:
            # 生成器内部本应自行兜底；此处再兜一层，保证工具协议永不抛异常。
            logger.warning("interactive_scene generator crashed: %s", type(exc).__name__)
            scene, generation_error = None, "scene generator failed unexpectedly"
        if scene is None:
            return _failure(
                f"interactive_scene failed: {generation_error}. "
                "Do not retry the identical call; explain with plain text instead."
            )

    # ---- 3. 落盘（失败不阻断）与返回 ------------------------------------
    scene_id = store.new_scene_id()
    workspace_dir = str(kwargs.get("workspace_dir") or "").strip() or None
    store.save_scene_document(
        scene=scene,
        scene_id=scene_id,
        session_id=str(kwargs.get("session_id") or ""),
        turn_id=str(kwargs.get("turn_id") or ""),
        workspace_dir=workspace_dir,
    )
    summary = _summary_for(scene, scene_id, language)
    return ToolResult(
        content=summary,
        metadata={"interactive_scene": {"scene_id": scene_id, "dsl": scene}},
        success=True,
    )


__all__ = ["MAX_INTENT_CHARS", "MAX_TOPIC_CHARS", "execute_interactive_scene"]
