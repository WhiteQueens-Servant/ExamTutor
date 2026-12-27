"use client";

import type { ReactNode } from "react";
import { useTranslation } from "react-i18next";

import type {
  InteractiveScenePayload,
  SceneKind,
} from "@/lib/interactive-scene-types";

import FunctionGraphRenderer from "./FunctionGraphRenderer";
import ProofStepsRenderer from "./ProofStepsRenderer";
import Transform2DRenderer from "./Transform2DRenderer";
import VectorSpaceRenderer from "./VectorSpaceRenderer";
import "./scene-stage.css";

const KIND_LABEL_KEYS: Record<SceneKind, string> = {
  vector_space: "Vector space",
  transform_2d: "Matrix transform",
  function_graph: "Function graph",
  proof_steps: "Proof steps",
};

/** 已升级为「舞台」视觉的场景族；其余族暂沿用旧卡片样式，待样板验收后再统一。 */
const STAGE_KINDS: ReadonlySet<SceneKind> = new Set<SceneKind>(["vector_space", "transform_2d"]);

/**
 * 交互场景卡片外壳：按 kind 分发给确定性渲染器。
 * · 舞台版（vector_space / transform_2d）：黑底/纸感自适应的独立视觉舞台，头部为等宽眉题 + 衬线大标题；
 * · 旧版（function_graph / proof_steps）：沿用中性卡片 + 徽标头部，避免本次视觉迭代影响未改版场景。
 * 使用 scene_id 作为渲染器 key，重新生成的新场景会重置交互状态。
 */
export default function InteractiveSceneViewer({
  payload,
}: {
  payload: InteractiveScenePayload;
}) {
  const { t } = useTranslation();
  const { dsl, scene_id: sceneId } = payload;

  let body: ReactNode;
  switch (dsl.kind) {
    case "vector_space":
      body = <VectorSpaceRenderer key={sceneId} scene={dsl} />;
      break;
    case "transform_2d":
      body = <Transform2DRenderer key={sceneId} scene={dsl} />;
      break;
    case "function_graph":
      body = <FunctionGraphRenderer key={sceneId} scene={dsl} />;
      break;
    case "proof_steps":
      body = <ProofStepsRenderer key={sceneId} scene={dsl} />;
      break;
    default:
      body = (
        <p className="text-xs text-[var(--muted-foreground)]">
          {t("Scene data is invalid or unsupported.")}
        </p>
      );
  }

  const kindLabel = t(KIND_LABEL_KEYS[dsl.kind] ?? "Interactive scene");

  if (STAGE_KINDS.has(dsl.kind)) {
    return (
      <section
        aria-label={t("Interactive scene")}
        data-scene-kind={dsl.kind}
        data-scene-id={sceneId}
        className="scene-stage"
      >
        <header className="sc-head">
          <div className="sc-eyebrow">{kindLabel}</div>
          <h3 className="sc-title">{dsl.title}</h3>
          {dsl.subtitle ? <p className="sc-sub">{dsl.subtitle}</p> : null}
        </header>
        <div className="sc-body">{body}</div>
      </section>
    );
  }

  return (
    <section
      aria-label={t("Interactive scene")}
      data-scene-kind={dsl.kind}
      data-scene-id={sceneId}
      className="overflow-hidden rounded-xl border border-[var(--border)] bg-[var(--background)]"
    >
      <header className="flex items-start justify-between gap-3 border-b border-[var(--border)] px-3.5 py-2.5">
        <div className="min-w-0">
          <div className="flex flex-wrap items-center gap-2">
            <span className="inline-flex items-center rounded-full border border-[var(--border)] px-2 py-0.5 text-[10px] font-medium text-[var(--muted-foreground)]">
              {kindLabel}
            </span>
            <h3 className="min-w-0 truncate text-sm font-medium text-[var(--foreground)]">
              {dsl.title}
            </h3>
          </div>
          {dsl.subtitle ? (
            <p className="mt-1 text-xs text-[var(--muted-foreground)]">
              {dsl.subtitle}
            </p>
          ) : null}
        </div>
      </header>
      <div className="p-3.5">{body}</div>
    </section>
  );
}
