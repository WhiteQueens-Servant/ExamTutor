"""模板与模板参数解析测试。"""

from __future__ import annotations

import pytest

from deeptutor.scenes.templates import (
    TEMPLATE_IDS,
    build_from_template,
    parse_params_json,
)


@pytest.mark.parametrize("template_id", TEMPLATE_IDS)
@pytest.mark.parametrize("language", ["zh", "en"])
def test_all_templates_build_valid_scene(template_id: str, language: str) -> None:
    scene, errors = build_from_template(template_id, {}, language)
    assert errors == [], errors
    assert scene is not None
    assert scene["schema_version"] == "1.0"
    assert scene["title"]


def test_template_language_switches_copy() -> None:
    zh, _ = build_from_template("vector_projection", {}, "zh")
    en, _ = build_from_template("vector_projection", {}, "en")
    assert zh is not None and en is not None
    assert zh["title"] != en["title"]


def test_vector_projection_overrides_and_rejections() -> None:
    scene, errors = build_from_template(
        "vector_projection", {"a": [3, 1], "b": [4, -2], "show": ["dot", "angle"]}, "zh"
    )
    assert errors == [] and scene is not None
    assert scene["show"] == ["dot", "angle"]
    assert scene["vectors"][0]["x"] == 3.0

    _, errors = build_from_template("vector_projection", {"a": [0, 0], "b": [1, 1]}, "zh")
    assert errors and "non-zero" in errors[0]

    _, errors = build_from_template("vector_projection", {"c": [1, 2]}, "zh")
    assert errors and "unknown template parameter" in errors[0]

    _, errors = build_from_template("vector_projection", {"show": ["nope"]}, "zh")
    assert errors and "show" in errors[0]

    _, errors = build_from_template("vector_projection", {"a": [30, 0]}, "zh")
    assert errors and "within" in errors[0]


def test_matrix_transform_overrides_and_rejections() -> None:
    scene, errors = build_from_template(
        "matrix_transform", {"matrix": [[2, 1], [-1, 0.5]], "vector": [1, 2]}, "en"
    )
    assert errors == [] and scene is not None
    assert scene["matrix"] == [[2.0, 1.0], [-1.0, 0.5]]
    assert scene["vector"] == {"x": 1.0, "y": 2.0}

    _, errors = build_from_template("matrix_transform", {"matrix": [[4, 0], [0, 1]]}, "zh")
    assert errors and "within" in errors[0]

    _, errors = build_from_template("matrix_transform", {"matrix": [[1, 0]]}, "zh")
    assert errors and "2x2" in errors[0]


def test_function_param_overrides_and_rejections() -> None:
    scene, errors = build_from_template("function_param", {"expr": "a*cos(x)", "a": 1.5}, "zh")
    assert errors == [] and scene is not None
    assert scene["functions"][0]["expr"] == "a*cos(x)"
    assert scene["parameters"][0]["value"] == 1.5

    _, errors = build_from_template("function_param", {"expr": "eval(x)"}, "zh")
    assert errors and "invalid 'expr'" in errors[0]

    _, errors = build_from_template("function_param", {"a": 9}, "zh")
    assert errors and "within" in errors[0]


def test_proof_template_rejects_params() -> None:
    _, errors = build_from_template("proof_pythagoras", {"steps": []}, "zh")
    assert errors and "unknown template parameter" in errors[0]


def test_unknown_template_lists_allowed() -> None:
    scene, errors = build_from_template("nope", {}, "zh")
    assert scene is None and errors and "unknown template" in errors[0]
    for template_id in TEMPLATE_IDS:
        assert template_id in errors[0]


def test_parse_params_json() -> None:
    assert parse_params_json(None) == ({}, None)
    assert parse_params_json("") == ({}, None)
    assert parse_params_json('{"a": 1}') == ({"a": 1}, None)
    assert parse_params_json({"a": 1}) == ({"a": 1}, None)

    _, error = parse_params_json("{bad json")
    assert error and "not valid JSON" in error
    _, error = parse_params_json("[1, 2]")
    assert error and "JSON object" in error
    _, error = parse_params_json("x" * 2000)
    assert error and "too long" in error
    _, error = parse_params_json(123)
    assert error and "JSON object" in error
