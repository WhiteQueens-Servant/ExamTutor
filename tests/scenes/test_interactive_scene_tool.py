"""interactive_scene 工具与挂载策略测试。"""

from __future__ import annotations

import asyncio
import copy
import json
import re
from pathlib import Path

import pytest

from deeptutor.agents._shared.tool_composition import (
    AUTO_MOUNTED_TOOLS,
    ToolMountFlags,
    compose_enabled_tools,
)
from deeptutor.scenes import generator as generator_module
from deeptutor.scenes import service as service_module
from deeptutor.scenes import store as store_module
from deeptutor.scenes.templates import TEMPLATE_IDS
from deeptutor.tools.builtin import (
    BUILTIN_TOOL_TYPES,
    InteractiveSceneTool,
    USER_TOGGLEABLE_TOOL_NAMES,
)
from deeptutor.tools.prompting import load_prompt_hints

SCENE_ID_RE = re.compile(r"^scn_[0-9a-f]{12}$")

SCENE_FUNCTION = {
    "schema_version": "1.0",
    "kind": "function_graph",
    "title": "参数 a 与函数图像",
    "functions": [{"id": "f", "label": "f", "expr": "a*sin(x)"}],
    "domain": [-6.4, 6.4],
    "parameters": [{"name": "a", "label": "a", "value": 1, "min": -2, "max": 2, "step": 0.1}],
}


class _FakePathService:
    """把 workspace 根指到 pytest tmp_path，避免测试污染真实 data/user。"""

    def __init__(self, root: Path) -> None:
        self.root = root

    def get_workspace_dir(self) -> Path:
        return self.root / "workspace"

    def get_task_workspace(self, feature: str, task_id: str) -> Path:
        return self.root / "workspace" / feature / task_id


@pytest.fixture()
def fake_paths(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> _FakePathService:
    fake = _FakePathService(tmp_path)
    monkeypatch.setattr(store_module, "_get_path_service", lambda: fake)
    return fake


def _execute(**kwargs):
    base = dict(
        topic="向量的投影",
        scene_kind="vector_space",
        intent="观察投影",
        language="zh",
        session_id="sess1",
        turn_id="turn1",
    )
    base.update(kwargs)
    return asyncio.run(InteractiveSceneTool().execute(**base))


def _forbid_llm(monkeypatch: pytest.MonkeyPatch) -> None:
    async def _boom(**kwargs):
        raise AssertionError("generator must not be called on the template path")

    monkeypatch.setattr(generator_module, "generate_scene", _boom)


def test_tool_definition_schema_and_mount_flags() -> None:
    tool = InteractiveSceneTool()
    definition = tool.get_definition()
    assert definition.name == "interactive_scene"
    assert InteractiveSceneTool in BUILTIN_TOOL_TYPES
    assert "interactive_scene" in AUTO_MOUNTED_TOOLS
    assert "interactive_scene" not in USER_TOGGLEABLE_TOOL_NAMES

    schema = definition.to_openai_schema()
    function = schema["function"]
    assert function["name"] == "interactive_scene"
    properties = function["parameters"]["properties"]
    assert set(properties) == {"topic", "scene_kind", "intent", "template", "params_json"}
    assert function["parameters"]["required"] == ["topic", "scene_kind"]
    assert set(properties["scene_kind"]["enum"]) == {
        "vector_space",
        "transform_2d",
        "function_graph",
        "proof_steps",
    }
    assert set(properties["template"]["enum"]) == set(TEMPLATE_IDS)


@pytest.mark.parametrize("language", ["zh", "en"])
def test_prompt_hints_load_in_both_languages(language: str) -> None:
    hints = load_prompt_hints("interactive_scene", language=language)
    assert hints.short_description
    assert hints.when_to_use
    assert hints.guideline
    assert hints.phase == "exploration"


class _StubTool:
    def __init__(self, name: str) -> None:
        self.name = name


class _StubRegistry:
    def get_enabled(self, names: list[str]) -> list[_StubTool]:
        return [_StubTool(name) for name in names]


def test_compose_enabled_tools_always_mounts_interactive_scene() -> None:
    composed = compose_enabled_tools(
        registry=_StubRegistry(),
        requested_tools=[],
        optional_whitelist=[],
        mount_flags=ToolMountFlags(),
    )
    assert "interactive_scene" in composed
    assert composed.index("interactive_scene") > composed.index("ask_user")


def test_template_path_success_without_llm(
    monkeypatch: pytest.MonkeyPatch, fake_paths: _FakePathService, tmp_path: Path
) -> None:
    _forbid_llm(monkeypatch)
    workdir = str(fake_paths.get_task_workspace("chat", "turn1"))
    result = _execute(
        template="vector_projection",
        params_json='{"a":[3,1],"b":[4,-2]}',
        workspace_dir=workdir,
    )
    assert result.success is True
    assert result.sources == []
    payload = result.metadata["interactive_scene"]
    scene_id = payload["scene_id"]
    assert SCENE_ID_RE.match(scene_id)
    dsl = payload["dsl"]
    assert dsl["kind"] == "vector_space"
    assert dsl["vectors"][0]["label"] == "a"
    # 摘要给模型：带 scene_id 与交互提示，但不泄漏 DSL 细节。
    assert scene_id in result.content
    assert "拖动" in result.content
    assert '"vectors"' not in result.content
    assert '"kind"' not in result.content

    saved = tmp_path / "workspace" / "chat" / "turn1" / "interactive_scenes" / f"{scene_id}.json"
    assert saved.is_file()
    document = json.loads(saved.read_text(encoding="utf-8"))
    assert document["scene"] == dsl
    assert document["session_id"] == "sess1"
    assert document["turn_id"] == "turn1"


def test_workspace_escape_falls_back_inside_user_root(
    monkeypatch: pytest.MonkeyPatch, fake_paths: _FakePathService, tmp_path: Path
) -> None:
    _forbid_llm(monkeypatch)
    evil_dir = tmp_path.parent / "evil-outside-workspace"
    result = _execute(
        topic="勾股定理",
        scene_kind="proof_steps",
        template="proof_pythagoras",
        params_json="",
        language="en",
        turn_id="turn2",
        workspace_dir=str(evil_dir),
    )
    assert result.success is True
    assert not (evil_dir / "interactive_scenes").exists()
    scene_id = result.metadata["interactive_scene"]["scene_id"]
    safe_file = (
        tmp_path / "workspace" / "chat" / "turn2" / "interactive_scenes" / f"{scene_id}.json"
    )
    assert safe_file.is_file()
    assert "click Next" in result.content


def test_weird_turn_id_cannot_escape_or_crash(
    monkeypatch: pytest.MonkeyPatch, fake_paths: _FakePathService, tmp_path: Path
) -> None:
    _forbid_llm(monkeypatch)
    result = _execute(
        topic="勾股定理",
        scene_kind="proof_steps",
        template="proof_pythagoras",
        language="zh",
        turn_id="../../outside",
    )
    assert result.success is True
    scene_id = result.metadata["interactive_scene"]["scene_id"]
    matches = list((tmp_path / "workspace" / "chat").rglob(f"{scene_id}.json"))
    assert len(matches) == 1
    assert matches[0].resolve().is_relative_to((tmp_path / "workspace").resolve())


def test_llm_fallback_path_calls_generator(
    monkeypatch: pytest.MonkeyPatch, fake_paths: _FakePathService
) -> None:
    captured: dict = {}

    async def fake_generate(**kwargs):
        captured.update(kwargs)
        return copy.deepcopy(SCENE_FUNCTION), None

    monkeypatch.setattr(generator_module, "generate_scene", fake_generate)
    result = _execute(
        topic="y = a sin x 的参数意义",
        scene_kind="function_graph",
        intent="调节 a 观察振幅",
        language="en",
    )
    assert result.success is True
    assert captured["scene_kind"] == "function_graph"
    assert captured["topic"].startswith("y = a sin x")
    assert captured["language"] == "en"
    assert captured["params"] == {}
    payload = result.metadata["interactive_scene"]
    assert payload["dsl"]["kind"] == "function_graph"
    assert "Interactive scene" in result.content
    assert "slider" in result.content
    assert SCENE_ID_RE.match(payload["scene_id"])


def test_llm_failure_returns_protocol_failure(
    monkeypatch: pytest.MonkeyPatch, fake_paths: _FakePathService
) -> None:
    async def fake_generate(**kwargs):
        return None, "scene generation timed out"

    monkeypatch.setattr(generator_module, "generate_scene", fake_generate)
    result = _execute(scene_kind="function_graph", template="", params_json="")
    assert result.success is False
    assert "scene generation timed out" in result.content
    assert "Do not retry" in result.content
    assert "interactive_scene" not in result.metadata
    assert result.metadata.get("error")


def test_generator_exception_is_contained(monkeypatch: pytest.MonkeyPatch) -> None:
    async def exploding_generate(**kwargs):
        raise RuntimeError("unexpected crash with /secret/path")

    monkeypatch.setattr(service_module.generator, "generate_scene", exploding_generate)
    result = _execute(scene_kind="function_graph", template="")
    assert result.success is False
    assert "failed unexpectedly" in result.content
    assert "/secret/path" not in result.content
    assert "interactive_scene" not in result.metadata


@pytest.mark.parametrize(
    ("kwargs", "expected_fragment"),
    [
        ({"topic": "   "}, "'topic' is required"),
        ({"scene_kind": "nope"}, "unsupported scene_kind"),
        ({"template": "missing_template"}, "unknown template"),
        (
            {"scene_kind": "proof_steps", "template": "vector_projection"},
            "builds a 'vector_space' scene",
        ),
        ({"template": "vector_projection", "params_json": "{bad"}, "not valid JSON"),
        ({"template": "vector_projection", "params_json": "[1,2]"}, "JSON object"),
        (
            {"template": "proof_pythagoras", "scene_kind": "proof_steps", "params_json": '{"x":1}'},
            "invalid template parameters",
        ),
        (
            {"template": "vector_projection", "params_json": '{"a":[30,0]}'},
            "invalid template parameters",
        ),
    ],
)
def test_invalid_arguments_return_success_false(
    monkeypatch: pytest.MonkeyPatch,
    fake_paths: _FakePathService,
    kwargs: dict,
    expected_fragment: str,
) -> None:
    _forbid_llm(monkeypatch)
    result = _execute(**kwargs)
    assert result.success is False
    assert expected_fragment in result.content
    assert "interactive_scene" not in result.metadata
