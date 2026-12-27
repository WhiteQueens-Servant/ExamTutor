/**
 * interactive_scene 场景的 TypeScript 类型与事件提取器。
 *
 * 与后端 `deeptutor/scenes/dsl.py` 的 Scene DSL 一一对应（schema_version 1.0）。
 * 场景载荷由 `tool_result.metadata.tool_metadata.interactive_scene` 携带，
 * 随 assistant 消息 events 持久化，因此刷新/重放也能恢复渲染。
 */

import type { StreamEvent } from "./unified-ws";

export type SceneKind =
  | "vector_space"
  | "transform_2d"
  | "function_graph"
  | "proof_steps";

export interface VectorSpec {
  id: string;
  label: string;
  x: number;
  y: number;
}

export type VectorShow =
  | "coordinates"
  | "sum"
  | "dot"
  | "angle"
  | "projection";

export interface VectorSpaceScene {
  schema_version: "1.0";
  kind: "vector_space";
  title: string;
  subtitle?: string;
  vectors: VectorSpec[];
  show?: VectorShow[];
}

export type TransformShow = "grid" | "basis" | "image";

export interface Transform2DScene {
  schema_version: "1.0";
  kind: "transform_2d";
  title: string;
  subtitle?: string;
  matrix: number[][];
  vector: { x: number; y: number };
  show?: TransformShow[];
}

export interface FunctionCurve {
  id: string;
  label: string;
  expr: string;
}

export interface GraphParameter {
  name: string;
  label: string;
  value: number;
  min: number;
  max: number;
  step: number;
}

export interface FunctionGraphScene {
  schema_version: "1.0";
  kind: "function_graph";
  title: string;
  subtitle?: string;
  functions: FunctionCurve[];
  domain: number[];
  parameters?: GraphParameter[];
}

export interface ProofStep {
  title: string;
  body: string;
}

export interface ProofStepsScene {
  schema_version: "1.0";
  kind: "proof_steps";
  title: string;
  subtitle?: string;
  steps: ProofStep[];
  takeaway?: string;
}

export type SceneDsl =
  | VectorSpaceScene
  | Transform2DScene
  | FunctionGraphScene
  | ProofStepsScene;

export interface InteractiveScenePayload {
  scene_id: string;
  dsl: SceneDsl;
}

const SCENE_KINDS: ReadonlySet<string> = new Set([
  "vector_space",
  "transform_2d",
  "function_graph",
  "proof_steps",
]);

function isRecord(value: unknown): value is Record<string, unknown> {
  return Boolean(value) && typeof value === "object" && !Array.isArray(value);
}

/** 最小结构校验：任何字段缺失/类型不符都返回 null，绝不让坏数据拖垮消息气泡。 */
function normaliseScenePayload(raw: unknown): InteractiveScenePayload | null {
  if (!isRecord(raw)) return null;
  const sceneId = typeof raw.scene_id === "string" ? raw.scene_id.trim() : "";
  const dsl = raw.dsl;
  if (!sceneId || !isRecord(dsl)) return null;
  if (typeof dsl.kind !== "string" || !SCENE_KINDS.has(dsl.kind)) return null;
  if (typeof dsl.title !== "string" || !dsl.title.trim()) return null;

  if (dsl.kind === "vector_space" && !Array.isArray(dsl.vectors)) return null;
  if (dsl.kind === "transform_2d") {
    if (!Array.isArray(dsl.matrix) || !isRecord(dsl.vector)) return null;
  }
  if (dsl.kind === "function_graph") {
    if (!Array.isArray(dsl.functions) || !Array.isArray(dsl.domain)) return null;
  }
  if (dsl.kind === "proof_steps" && !Array.isArray(dsl.steps)) return null;

  return { scene_id: sceneId, dsl: dsl as unknown as SceneDsl };
}

/**
 * 从一条 assistant 消息的 events 里取最近一次成功生成的场景。
 * 失败的工具调用没有 interactive_scene 元数据，不会覆盖已成功的场景。
 */
export function extractInteractiveScene(
  events?: StreamEvent[] | null,
): InteractiveScenePayload | null {
  if (!Array.isArray(events) || events.length === 0) return null;
  let latest: InteractiveScenePayload | null = null;
  for (const event of events) {
    if (!event || event.type !== "tool_result") continue;
    const meta = isRecord(event.metadata) ? event.metadata : null;
    const toolMeta = meta && isRecord(meta.tool_metadata) ? meta.tool_metadata : null;
    if (!toolMeta) continue;
    const candidate = normaliseScenePayload(toolMeta.interactive_scene);
    if (candidate) latest = candidate;
  }
  return latest;
}
