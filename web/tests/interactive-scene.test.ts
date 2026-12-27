import test from "node:test";
import assert from "node:assert/strict";

import { extractInteractiveScene } from "../lib/interactive-scene-types";
import type { StreamEvent } from "../lib/unified-ws";
import {
  compileExpression,
  SceneExpressionError,
} from "../components/interactive-scene/expression";

function event(
  type: StreamEvent["type"],
  metadata: Record<string, unknown> = {},
): StreamEvent {
  return {
    type,
    source: "test",
    stage: "acting",
    content: "",
    metadata,
    session_id: "session-1",
    turn_id: "turn-1",
    seq: 1,
    timestamp: 0,
  };
}

function sceneEvent(sceneId: string, kind = "vector_space") {
  return event("tool_result", {
    tool_call_id: "call-1",
    tool_metadata: {
      interactive_scene: {
        scene_id: sceneId,
        dsl:
          kind === "vector_space"
            ? {
                schema_version: "1.0",
                kind: "vector_space",
                title: "Vectors",
                vectors: [{ id: "a", label: "a", x: 1, y: 2 }],
              }
            : { schema_version: "1.0", kind: "unknown_kind", title: "x" },
      },
    },
  });
}

test("extractor returns null without interactive_scene events", () => {
  assert.equal(extractInteractiveScene(undefined), null);
  assert.equal(extractInteractiveScene([]), null);
  assert.equal(
    extractInteractiveScene([event("tool_result", { tool_metadata: { ask_user: {} } })]),
    null,
  );
});

test("extractor reads the latest valid scene and ignores malformed payloads", () => {
  const payload = extractInteractiveScene([
    event("tool_result", { tool_metadata: { interactive_scene: { scene_id: "", dsl: {} } } }),
    sceneEvent("scn_aaaaaaaaaaaa"),
    // 失败的工具调用（无 interactive_scene）不应覆盖已有场景
    event("tool_result", { tool_metadata: { error: "boom" } }),
  ]);
  assert.ok(payload);
  assert.equal(payload?.scene_id, "scn_aaaaaaaaaaaa");
  assert.equal(payload?.dsl.kind, "vector_space");

  const latest = extractInteractiveScene([
    sceneEvent("scn_aaaaaaaaaaaa"),
    sceneEvent("scn_bbbbbbbbbbbb"),
  ]);
  assert.equal(latest?.scene_id, "scn_bbbbbbbbbbbb");

  // 未知 kind 被丢弃
  assert.equal(extractInteractiveScene([sceneEvent("scn_cccccccccccc", "weird")]), null);
});

test("expression evaluator computes arithmetic with math precedence", () => {
  const evaluate = (expr: string, vars: Record<string, number> = {}) =>
    compileExpression(expr, Object.keys(vars))(vars);

  assert.equal(evaluate("1 + 2 * 3"), 7);
  assert.equal(evaluate("2^3^2"), 512);
  assert.equal(evaluate("-x^2", { x: 2 }), -4);
  assert.equal(evaluate("(-x)^2", { x: 2 }), 4);
  assert.equal(evaluate("2^-1"), 0.5);
  assert.equal(evaluate("a*sin(x)", { a: 2, x: Math.PI / 2 }), 2);
  assert.equal(evaluate("pi"), Math.PI);
  assert.equal(evaluate("min(x, 2) + max(x, 5)", { x: 3 }), 7);
  assert.equal(evaluate("a*sin(x)", { a: 1, x: 0 }), 0);
});

test("expression evaluator rejects anything outside the whitelist", () => {
  assert.throws(() => compileExpression("b*x", ["x"]), SceneExpressionError);
  assert.throws(() => compileExpression("eval(x)", ["x"]), SceneExpressionError);
  assert.throws(() => compileExpression("x.__class__", ["x"]), SceneExpressionError);
  assert.throws(() => compileExpression("min(x)", ["x"]), SceneExpressionError);
  assert.throws(() => compileExpression("x +", ["x"]), SceneExpressionError);
  assert.throws(() => compileExpression("x y", ["x"]), SceneExpressionError);
  assert.throws(() => compileExpression("", ["x"]), SceneExpressionError);
});

test("compiled expressions are cached per expression/variables pair", () => {
  const first = compileExpression("a*x + 1", ["x", "a"]);
  const second = compileExpression("a*x + 1", ["x", "a"]);
  assert.equal(first, second);
  assert.equal(first({ x: 2, a: 3 }), 7);
});
