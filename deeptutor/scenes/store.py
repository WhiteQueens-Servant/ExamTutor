"""场景产物落盘（per-user 任务工作区内的 JSON，仅作审计/回放，不经静态路由公开）。

注意：前端渲染依赖的是 ``tool_result`` 里内联的场景元数据；这里落盘失败不会阻断场景展示。
"""

from __future__ import annotations

import json
import logging
import os
import re
import uuid
from datetime import datetime, timezone
from pathlib import Path

logger = logging.getLogger(__name__)


def _get_path_service():
    """延迟获取路径服务。

    说明：``path_service`` 会经 ``runtime`` 间接导入 ``tools.builtin``，而 ``tools.builtin``
    在顶层导入本模块；顶层 import 会形成循环依赖，因此放到函数内按需导入。
    """
    from deeptutor.services.path_service import get_path_service

    return get_path_service()


SCENE_ID_PATTERN = re.compile(r"^scn_[0-9a-f]{12}$")
# 落盘文档（含 scene_id/时间/会话信息）的安全上限，远大于单场景上限 30KB。
MAX_STORED_SCENE_CHARS = 64_000
SCENES_SUBDIR = "interactive_scenes"


def new_scene_id() -> str:
    """生成服务端唯一的场景 id（12 位十六进制，无用户输入成分）。"""
    return f"scn_{uuid.uuid4().hex[:12]}"


def _resolve_scenes_dir(workspace_dir: str | None, session_id: str, turn_id: str) -> Path:
    """解析允许写入的场景目录，并确保它位于当前用户的 workspace 根之下。"""
    path_service = _get_path_service()
    root = path_service.get_workspace_dir().resolve()

    candidate: Path | None = None
    if workspace_dir:
        try:
            candidate = Path(workspace_dir).expanduser().resolve()
        except (OSError, RuntimeError):
            candidate = None
    if candidate is None:
        task_key = (turn_id or session_id or "adhoc").strip() or "adhoc"
        # task_key 仅来自服务端注入的 turn/session id，仍做一次字符白名单以防未来直调传入怪值。
        safe_key = re.sub(r"[^A-Za-z0-9_.-]", "_", task_key)[:80] or "adhoc"
        candidate = path_service.get_task_workspace("chat", safe_key).resolve()

    # 任何越出用户 workspace 根的目录都回退到 path_service 解析，防止目录穿越写文件。
    try:
        candidate.relative_to(root)
    except ValueError:
        task_key = (turn_id or session_id or "adhoc").strip() or "adhoc"
        safe_key = re.sub(r"[^A-Za-z0-9_.-]", "_", task_key)[:80] or "adhoc"
        candidate = path_service.get_task_workspace("chat", safe_key).resolve()
    return candidate / SCENES_SUBDIR


def save_scene_document(
    *,
    scene: dict,
    scene_id: str,
    session_id: str = "",
    turn_id: str = "",
    workspace_dir: str | None = None,
) -> str | None:
    """把场景文档写入任务工作区；失败返回 ``None``（只记录告警，不抛出）。"""
    if not SCENE_ID_PATTERN.match(str(scene_id or "")):
        logger.warning("invalid scene_id rejected for persistence")
        return None

    document = {
        "scene_id": scene_id,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "session_id": session_id,
        "turn_id": turn_id,
        "scene": scene,
    }
    try:
        payload = json.dumps(document, ensure_ascii=False, separators=(",", ":"))
        if len(payload) > MAX_STORED_SCENE_CHARS:
            logger.warning("scene document too large to persist: %d chars", len(payload))
            return None
        scenes_dir = _resolve_scenes_dir(workspace_dir, session_id=session_id, turn_id=turn_id)
        scenes_dir.mkdir(parents=True, exist_ok=True)
        # 先写临时文件再 os.replace，避免读到半截 JSON。
        tmp_path = scenes_dir / f".{scene_id}.tmp"
        final_path = scenes_dir / f"{scene_id}.json"
        tmp_path.write_text(payload, encoding="utf-8")
        os.replace(tmp_path, final_path)
        return str(final_path)
    except Exception as exc:
        logger.warning("failed to persist interactive scene %s: %s", scene_id, type(exc).__name__)
        return None


__all__ = [
    "MAX_STORED_SCENE_CHARS",
    "SCENES_SUBDIR",
    "SCENE_ID_PATTERN",
    "new_scene_id",
    "save_scene_document",
]
