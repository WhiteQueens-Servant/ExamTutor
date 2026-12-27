"""LLM 兜底生成器测试（不访问真实网络/LLM，全部 monkeypatch）。"""

from __future__ import annotations

import asyncio
import copy
import json

import pytest

from deeptutor.scenes import generator

VALID_FUNCTION = {
    "schema_version": "1.0",
    "kind": "function_graph",
    "title": "参数 a 与函数图像",
    "functions": [{"id": "f", "label": "f", "expr": "a*sin(x)"}],
    "domain": [-6.4, 6.4],
    "parameters": [{"name": "a", "label": "a", "value": 1, "min": -2, "max": 2, "step": 0.1}],
}


def _run_generate(**kwargs):
    defaults = dict(scene_kind="function_graph", topic="y=a sin x", intent="watch a", language="zh")
    defaults.update(kwargs)
    return asyncio.run(generator.generate_scene(**defaults))


def test_valid_json_with_code_fence_is_accepted(monkeypatch: pytest.MonkeyPatch) -> None:
    captured: dict[str, str] = {}

    async def fake_stream(*, prompt: str, system_prompt: str) -> str:
        captured["prompt"] = prompt
        captured["system_prompt"] = system_prompt
        return "```json\n" + json.dumps(VALID_FUNCTION, ensure_ascii=False) + "\n```"

    monkeypatch.setattr(generator, "_collect_llm_text", fake_stream)
    scene, error = _run_generate(params={"a": 1})
    assert error is None and scene is not None
    assert scene["kind"] == "function_graph"
    assert "y=a sin x" in captured["prompt"]
    assert "Output language: Chinese" in captured["prompt"]
    assert "vector_space" not in captured["system_prompt"]  # 系统提示只讲通用硬规则


def test_invalid_then_valid_retries_with_errors(monkeypatch: pytest.MonkeyPatch) -> None:
    prompts: list[str] = []
    invalid = copy.deepcopy(VALID_FUNCTION)
    invalid["functions"][0]["expr"] = "eval(x)"
    responses = [json.dumps(invalid), json.dumps(VALID_FUNCTION)]

    async def fake_stream(*, prompt: str, system_prompt: str) -> str:
        prompts.append(prompt)
        return responses[len(prompts) - 1]

    monkeypatch.setattr(generator, "_collect_llm_text", fake_stream)
    scene, error = _run_generate()
    assert error is None and scene is not None
    assert len(prompts) == 2
    assert "Previous attempt failed validation" in prompts[1]
    assert "invalid" in prompts[1]


def test_two_invalid_attempts_return_error(monkeypatch: pytest.MonkeyPatch) -> None:
    invalid = copy.deepcopy(VALID_FUNCTION)
    invalid["unexpected"] = "field"
    calls = 0

    async def fake_stream(*, prompt: str, system_prompt: str) -> str:
        nonlocal calls
        calls += 1
        return json.dumps(invalid)

    monkeypatch.setattr(generator, "_collect_llm_text", fake_stream)
    scene, error = _run_generate()
    assert scene is None
    assert error and "did not pass validation after retry" in error
    assert calls == generator.MAX_ATTEMPTS == 2


def test_non_json_output_is_retried_then_fails(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = 0

    async def fake_stream(*, prompt: str, system_prompt: str) -> str:
        nonlocal calls
        calls += 1
        return "sorry, I cannot produce JSON here"

    monkeypatch.setattr(generator, "_collect_llm_text", fake_stream)
    scene, error = _run_generate()
    assert scene is None and error and "did not pass validation after retry" in error
    assert calls == 2


def test_llm_exception_is_swallowed_into_readable_error(monkeypatch: pytest.MonkeyPatch) -> None:
    async def fake_stream(*, prompt: str, system_prompt: str) -> str:
        raise RuntimeError("api key missing: secret-token-123")

    monkeypatch.setattr(generator, "_collect_llm_text", fake_stream)
    scene, error = _run_generate()
    assert scene is None
    assert error and "unavailable" in error
    assert "secret-token-123" not in error


def test_timeout_returns_timeout_error(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(generator, "GENERATION_TIMEOUT_S", 0.02)

    async def slow_stream(*, prompt: str, system_prompt: str) -> str:
        await asyncio.sleep(0.2)
        return json.dumps(VALID_FUNCTION)

    monkeypatch.setattr(generator, "_collect_llm_text", slow_stream)
    scene, error = _run_generate()
    assert scene is None and error and "timed out" in error


def test_unknown_kind_rejected_before_llm(monkeypatch: pytest.MonkeyPatch) -> None:
    async def fake_stream(*, prompt: str, system_prompt: str) -> str:
        raise AssertionError("should not be called")

    monkeypatch.setattr(generator, "_collect_llm_text", fake_stream)
    scene, error = _run_generate(scene_kind="nope")
    assert scene is None and error and "unsupported scene kind" in error
