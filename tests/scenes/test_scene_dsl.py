"""Scene DSL 模型与校验器测试。"""

from __future__ import annotations

import copy

import pytest

from deeptutor.scenes import validator as validator_module
from deeptutor.scenes.dsl import MAX_SCENE_JSON_CHARS
from deeptutor.scenes.validator import validate_scene_dict

VALID_VECTOR = {
    "schema_version": "1.0",
    "kind": "vector_space",
    "title": "向量的投影",
    "subtitle": "拖动观察",
    "vectors": [
        {"id": "a", "label": "a", "x": 3, "y": 1},
        {"id": "b", "label": "b", "x": 4, "y": -2},
    ],
    "show": ["coordinates", "dot", "dot"],
}

VALID_TRANSFORM = {
    "schema_version": "1.0",
    "kind": "transform_2d",
    "title": "矩阵变换",
    "matrix": [[1, 0.6], [0.3, 1.2]],
    "vector": {"x": 2, "y": 1},
    "show": ["grid", "basis", "image"],
}

VALID_FUNCTION = {
    "schema_version": "1.0",
    "kind": "function_graph",
    "title": "参数 a 与函数图像",
    "functions": [{"id": "f", "label": "f", "expr": "a*sin(x)"}],
    "domain": [-6.4, 6.4],
    "parameters": [{"name": "a", "label": "a", "value": 1, "min": -2, "max": 2, "step": 0.1}],
}

VALID_PROOF = {
    "schema_version": "1.0",
    "kind": "proof_steps",
    "title": "勾股定理",
    "steps": [
        {"title": "设定", "body": "直角边 $a=3$、$b=4$"},
        {"title": "结论", "body": "$c=\\sqrt{25}=5$"},
    ],
    "takeaway": "边长的平方关系",
}


@pytest.mark.parametrize("scene", [VALID_VECTOR, VALID_TRANSFORM, VALID_FUNCTION, VALID_PROOF])
def test_valid_scenes_pass_and_normalize(scene: dict) -> None:
    normalized, errors = validate_scene_dict(copy.deepcopy(scene))
    assert errors == []
    assert normalized is not None
    assert normalized["schema_version"] == "1.0"
    assert normalized["kind"] == scene["kind"]


def test_show_list_is_deduplicated() -> None:
    normalized, errors = validate_scene_dict(copy.deepcopy(VALID_VECTOR))
    assert errors == [] and normalized is not None
    assert normalized["show"] == ["coordinates", "dot"]


def test_rejects_missing_schema_version_default_filled() -> None:
    data = copy.deepcopy(VALID_PROOF)
    data.pop("schema_version")
    normalized, errors = validate_scene_dict(data)
    assert errors == [] and normalized is not None
    assert normalized["schema_version"] == "1.0"


def test_rejects_unknown_kind_and_kind_mismatch() -> None:
    data = copy.deepcopy(VALID_VECTOR)
    data["kind"] = "unknown_kind"
    scene, errors = validate_scene_dict(data)
    assert scene is None and errors and "unsupported scene kind" in errors[0]

    scene, errors = validate_scene_dict(copy.deepcopy(VALID_PROOF), expected_kind="vector_space")
    assert scene is None and errors and "does not match expected kind" in errors[0]


def test_rejects_extra_fields() -> None:
    top_extra = copy.deepcopy(VALID_VECTOR)
    top_extra["html"] = "<script>alert(1)</script>"
    scene, errors = validate_scene_dict(top_extra)
    assert scene is None and errors

    nested_extra = copy.deepcopy(VALID_VECTOR)
    nested_extra["vectors"][0]["color"] = "#f00"
    scene, errors = validate_scene_dict(nested_extra)
    assert scene is None and errors


def test_rejects_bad_vector_values_and_duplicate_ids() -> None:
    out_of_range = copy.deepcopy(VALID_VECTOR)
    out_of_range["vectors"][0]["x"] = 42
    scene, errors = validate_scene_dict(out_of_range)
    assert scene is None and errors

    duplicate = copy.deepcopy(VALID_VECTOR)
    duplicate["vectors"][1]["id"] = "a"
    scene, errors = validate_scene_dict(duplicate)
    assert scene is None and errors and "unique" in errors[0]

    non_finite = copy.deepcopy(VALID_VECTOR)
    non_finite["vectors"][0]["y"] = float("nan")
    scene, errors = validate_scene_dict(non_finite)
    assert scene is None and errors


def test_rejects_bad_transform_matrix_and_vector() -> None:
    wrong_shape = copy.deepcopy(VALID_TRANSFORM)
    wrong_shape["matrix"] = [[1, 2, 3], [4, 5, 6]]
    scene, errors = validate_scene_dict(wrong_shape)
    assert scene is None and errors

    too_large = copy.deepcopy(VALID_TRANSFORM)
    too_large["matrix"] = [[9, 0], [0, 1]]
    scene, errors = validate_scene_dict(too_large)
    assert scene is None and errors

    bad_vector = copy.deepcopy(VALID_TRANSFORM)
    bad_vector["vector"]["x"] = 9
    scene, errors = validate_scene_dict(bad_vector)
    assert scene is None and errors


def test_rejects_bad_function_graph_parts() -> None:
    bad_expr = copy.deepcopy(VALID_FUNCTION)
    bad_expr["functions"][0]["expr"] = "sin(b*x)"
    scene, errors = validate_scene_dict(bad_expr)
    assert scene is None and errors and "unknown variable" in errors[0]

    reserved_param = copy.deepcopy(VALID_FUNCTION)
    reserved_param["parameters"][0]["name"] = "e"
    scene, errors = validate_scene_dict(reserved_param)
    assert scene is None and errors and "reserved" in errors[0]

    bad_range = copy.deepcopy(VALID_FUNCTION)
    bad_range["parameters"][0]["value"] = 3
    scene, errors = validate_scene_dict(bad_range)
    assert scene is None and errors

    bad_step = copy.deepcopy(VALID_FUNCTION)
    bad_step["parameters"][0]["step"] = 10
    scene, errors = validate_scene_dict(bad_step)
    assert scene is None and errors

    bad_domain = copy.deepcopy(VALID_FUNCTION)
    bad_domain["domain"] = [5, 5.1]
    scene, errors = validate_scene_dict(bad_domain)
    assert scene is None and errors


def test_rejects_bad_proof_steps() -> None:
    one_step = copy.deepcopy(VALID_PROOF)
    one_step["steps"] = one_step["steps"][:1]
    scene, errors = validate_scene_dict(one_step)
    assert scene is None and errors

    too_many = copy.deepcopy(VALID_PROOF)
    too_many["steps"] = [{"title": f"step {i}", "body": "body"} for i in range(9)]
    scene, errors = validate_scene_dict(too_many)
    assert scene is None and errors

    too_long = copy.deepcopy(VALID_PROOF)
    too_long["steps"][0]["body"] = "x" * 401
    scene, errors = validate_scene_dict(too_long)
    assert scene is None and errors


def test_rejects_non_dict_and_oversized_scene(monkeypatch: pytest.MonkeyPatch) -> None:
    scene, errors = validate_scene_dict(["not", "a", "dict"])
    assert scene is None and errors

    assert MAX_SCENE_JSON_CHARS >= 10_000
    # 用较小的阈值验证超限逻辑（schema 本身的字段上限远小于 30KB）。
    monkeypatch.setattr(validator_module, "MAX_SCENE_JSON_CHARS", 50)
    scene, errors = validate_scene_dict(copy.deepcopy(VALID_PROOF))
    assert scene is None and errors and "too large" in errors[0]
