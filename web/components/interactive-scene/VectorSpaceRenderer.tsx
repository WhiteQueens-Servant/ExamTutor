"use client";

import { useEffect, useRef, useState } from "react";
import type {
  KeyboardEvent as ReactKeyboardEvent,
  PointerEvent as ReactPointerEvent,
} from "react";
import { useTranslation } from "react-i18next";

import type { VectorSpaceScene } from "@/lib/interactive-scene-types";

import { arrowHeadPoints, clamp, fmtValue } from "./svg-utils";

const VECTOR_COLORS = ["var(--sc-teal)", "var(--sc-blue)", "var(--sc-violet)", "var(--sc-coral)"];
const VECTOR_GLOWS = [
  "drop-shadow(0 0 var(--sc-glow-r-strong) var(--sc-teal-glow))",
  "drop-shadow(0 0 var(--sc-glow-r-strong) var(--sc-blue-glow))",
  "drop-shadow(0 0 var(--sc-glow-r-strong) rgba(109, 40, 217, 0.45))",
  "drop-shadow(0 0 var(--sc-glow-r-strong) var(--sc-coral-glow))",
];
const VECTOR_ARROW_CLASSES = ["vs-arrow--a", "vs-arrow--b", "vs-arrow--c", "vs-arrow--d"];
const VECTOR_LABEL_CLASSES = ["vs-label--a", "vs-label--b", "vs-label--c", "vs-label--d"];
const LIMIT = 10;
const PAD = 0.7;
const SIZE = (LIMIT + PAD) * 2;

interface VectorState {
  id: string;
  label: string;
  x: number;
  y: number;
}

/**
 * 向量空间渲染器（舞台视觉版）：SVG 声明式绘制，端点可用指针拖动（Pointer Events + 指针捕获），
 * 也可聚焦后用方向键微调。指针在卡片上移动时整块画面做轻微 3D 倾斜视差；拖动期间锁定为平面，
 * 保证屏幕坐标到场景坐标的换算不被透视变换干扰。所有派生量都在本地实时计算。
 */
export default function VectorSpaceRenderer({ scene }: { scene: VectorSpaceScene }) {
  const { t } = useTranslation();
  const rootRef = useRef<HTMLDivElement>(null);
  const svgRef = useRef<SVGSVGElement>(null);
  const draggingRef = useRef<string | null>(null);
  const [activeId, setActiveId] = useState<string | null>(null);
  const [vectors, setVectors] = useState<VectorState[]>(() =>
    scene.vectors.map((item) => ({ ...item })),
  );
  const show = new Set(scene.show ?? ["coordinates"]);

  /** 指针视差：把归一化坐标写入 CSS 变量，驱动 .sc-tilt 的 3D 旋转（不触发 React 重渲染）。 */
  const setTilt = (px: number, py: number) => {
    const root = rootRef.current;
    if (!root) return;
    root.style.setProperty("--px", px.toFixed(3));
    root.style.setProperty("--py", py.toFixed(3));
  };

  const updateVector = (id: string, nextX: number, nextY: number) => {
    setVectors((prev) =>
      prev.map((item) =>
        item.id === id
          ? { ...item, x: clamp(nextX, -LIMIT, LIMIT), y: clamp(nextY, -LIMIT, LIMIT) }
          : item,
      ),
    );
  };

  /** 把指针的屏幕坐标换算成场景坐标（viewBox 为正方形，等比缩放无留边）。 */
  const clientToScene = (
    clientX: number,
    clientY: number,
  ): { x: number; y: number } | null => {
    const svg = svgRef.current;
    if (!svg) return null;
    const rect = svg.getBoundingClientRect();
    if (!rect.width || !rect.height) return null;
    const x = ((clientX - rect.left) / rect.width) * SIZE - (LIMIT + PAD);
    const y = LIMIT + PAD - ((clientY - rect.top) / rect.height) * SIZE;
    // 量化到 0.05，既保持拖动跟手又让读数稳定。
    return {
      x: clamp(Math.round(x * 20) / 20, -LIMIT, LIMIT),
      y: clamp(Math.round(y * 20) / 20, -LIMIT, LIMIT),
    };
  };

  const beginDrag = (event: ReactPointerEvent<SVGGElement>, id: string) => {
    event.preventDefault();
    draggingRef.current = id;
    setActiveId(id);
    event.currentTarget.setPointerCapture?.(event.pointerId);
    // 拖动时锁定平面：清掉倾斜，避免透视影响坐标换算。
    setTilt(0, 0);
  };

  const endDrag = (event: ReactPointerEvent<SVGGElement>) => {
    draggingRef.current = null;
    setActiveId(null);
    const target = event.currentTarget;
    if (target.hasPointerCapture?.(event.pointerId)) {
      target.releasePointerCapture(event.pointerId);
    }
  };

  const handleKeyDown = (event: ReactKeyboardEvent<SVGGElement>, index: number) => {
    const step = event.shiftKey ? 1 : 0.25;
    let dx = 0;
    let dy = 0;
    if (event.key === "ArrowLeft") dx = -step;
    else if (event.key === "ArrowRight") dx = step;
    else if (event.key === "ArrowUp") dy = step;
    else if (event.key === "ArrowDown") dy = -step;
    else return;
    event.preventDefault();
    const current = vectors[index];
    if (!current) return;
    updateVector(current.id, current.x + dx, current.y + dy);
  };

  const reset = () => setVectors(scene.vectors.map((item) => ({ ...item })));

  const handlePointerMove = (event: ReactPointerEvent<HTMLDivElement>) => {
    if (draggingRef.current) return;
    if (typeof window !== "undefined" && window.matchMedia?.("(prefers-reduced-motion: reduce)").matches) {
      return;
    }
    const root = rootRef.current;
    if (!root) return;
    const rect = root.getBoundingClientRect();
    if (!rect.width || !rect.height) return;
    const px = clamp(((event.clientX - rect.left) / rect.width) * 2 - 1, -1, 1);
    const py = clamp(((event.clientY - rect.top) / rect.height) * 2 - 1, -1, 1);
    setTilt(px, py);
  };

  const handlePointerLeave = () => {
    if (draggingRef.current) return;
    setTilt(0, 0);
  };

  // 场景重新生成（scene 变更）时清空视差残留。
  useEffect(() => {
    setTilt(0, 0);
  }, [scene]);

  // ---- 派生量：仅用前两个向量计算点积/夹角/投影（模板约定为 a、b） ----
  const first = vectors[0];
  const second = vectors[1];
  const hasPair = Boolean(first && second);
  const dot = hasPair ? first.x * second.x + first.y * second.y : Number.NaN;
  const lenFirst = hasPair ? Math.hypot(first.x, first.y) : Number.NaN;
  const lenSecond = hasPair ? Math.hypot(second.x, second.y) : Number.NaN;
  const cosTheta =
    hasPair && lenFirst > 1e-9 && lenSecond > 1e-9
      ? clamp(dot / (lenFirst * lenSecond), -1, 1)
      : Number.NaN;
  const angleDeg = Number.isFinite(cosTheta) ? (Math.acos(cosTheta) * 180) / Math.PI : Number.NaN;
  const projection =
    hasPair && lenFirst > 1e-9
      ? {
          x: (first.x * dot) / (lenFirst * lenFirst),
          y: (first.y * dot) / (lenFirst * lenFirst),
        }
      : null;
  const sumVector = vectors.reduce(
    (acc, item) => ({ x: acc.x + item.x, y: acc.y + item.y }),
    { x: 0, y: 0 },
  );
  // 和向量标签跟在箭头尖端内侧，并钳制在画布内，避免靠近边界时文字被裁掉。
  const sumLabel = {
    x: clamp(sumVector.x + (sumVector.x >= 0 ? -0.4 : 0.4), -LIMIT, LIMIT),
    y: clamp(
      -sumVector.y + (sumVector.y >= 0 ? -0.45 : 0.55),
      -(LIMIT + PAD - 0.6),
      LIMIT + PAD - 0.6,
    ),
  };

  const showDot = show.has("dot") && hasPair;
  const showAngle = show.has("angle") && hasPair;
  const showProjection = show.has("projection") && hasPair && Boolean(projection);
  const showLength = (showDot || showAngle) && hasPair;

  const gridLines = [];
  for (let value = -LIMIT; value <= LIMIT; value += 1) {
    const major = value % 5 === 0;
    const className = value === 0 ? "vs-axis" : major ? "vs-grid-major" : "vs-grid-minor";
    const width = value === 0 ? 0.075 : major ? 0.045 : 0.028;
    gridLines.push(
      <line
        key={`v-${value}`}
        className={className}
        x1={value}
        y1={-LIMIT}
        x2={value}
        y2={LIMIT}
        strokeWidth={width}
      />,
      <line
        key={`h-${value}`}
        className={className}
        x1={-LIMIT}
        y1={-value}
        x2={LIMIT}
        y2={-value}
        strokeWidth={width}
      />,
    );
  }

  const projectionVisible =
    showProjection &&
    projection !== null &&
    second !== undefined &&
    Math.hypot(projection.x, projection.y) > 1e-6;

  return (
    <div
      ref={rootRef}
      onPointerMove={handlePointerMove}
      onPointerLeave={handlePointerLeave}
    >
      <div className="sc-layout sc-layout--side">
        <div className={`sc-tilt-wrap${activeId ? " is-locked" : ""}`}>
          <div className="sc-floor-glow" aria-hidden="true" />
          <div className={`sc-tilt${activeId ? " sc-tilt--flat" : ""}`}>
            <svg
              ref={svgRef}
              viewBox={`${-(LIMIT + PAD)} ${-(LIMIT + PAD)} ${SIZE} ${SIZE}`}
              role="group"
              aria-label={scene.title}
              className="sc-svg"
            >
              <title>{scene.title}</title>
              <g className="vs-grid-wrap">
                {gridLines}
                {/* 坐标轴刻度提示（只标注 ±5，避免画面拥挤） */}
                {[5, -5].map((tick) => (
                  <g key={`tick-${tick}`}>
                    <text
                      className="vs-tick"
                      x={tick}
                      y={0.55}
                      textAnchor="middle"
                    >
                      {tick}
                    </text>
                    <text
                      className="vs-tick"
                      x={0.38}
                      y={-tick}
                      textAnchor="start"
                      dominantBaseline="central"
                    >
                      {tick}
                    </text>
                  </g>
                ))}
              </g>

              {/* 和向量（可选） */}
              {show.has("sum") && vectors.length >= 2 && (
                <g className="vs-sum-wrap">
                  <line
                    className="vs-sum"
                    x1={0}
                    y1={0}
                    x2={sumVector.x}
                    y2={-sumVector.y}
                    strokeWidth={0.075}
                  />
                  <polygon
                    className="vs-head"
                    points={arrowHeadPoints(sumVector.x, -sumVector.y, 0, 0, 0.5)}
                    fill="var(--sc-gold)"
                    style={{ animationDelay: "0.55s" }}
                  />
                  <text
                    className="vs-label vs-label--sum"
                    x={sumLabel.x}
                    y={sumLabel.y}
                    fontSize={0.6}
                    textAnchor="middle"
                  >
                    {"a+b"}
                  </text>
                </g>
              )}

              {/* b 在 a 上的投影（可选，参考图式“聚光带 + 垂直落线”） */}
              {projectionVisible && second && projection && (
                <g className="vs-proj">
                  <line
                    className="vs-proj-drop"
                    x1={second.x}
                    y1={-second.y}
                    x2={projection.x}
                    y2={-projection.y}
                  />
                  <line
                    className="vs-proj-band"
                    x1={0}
                    y1={0}
                    x2={projection.x}
                    y2={-projection.y}
                    strokeWidth={1.15}
                  />
                  <line
                    className="vs-arrow vs-arrow--proj"
                    pathLength={1}
                    x1={0}
                    y1={0}
                    x2={projection.x}
                    y2={-projection.y}
                    strokeWidth={0.1}
                  />
                </g>
              )}

              {/* 各向量本体与可拖动端点 */}
              {vectors.map((vector, index) => {
                const slot = index % 4;
                const color = VECTOR_COLORS[slot];
                const tipX = vector.x;
                const tipY = -vector.y;
                const delay = `${0.06 + index * 0.12}s`;
                const headDelay = `${0.46 + index * 0.12}s`;
                return (
                  <g key={vector.id} className="vs-vector">
                    <path
                      className={`vs-arrow ${VECTOR_ARROW_CLASSES[slot]}`}
                      d={`M0 0 L${tipX} ${tipY}`}
                      pathLength={1}
                      strokeWidth={0.15}
                      style={{ animationDelay: delay }}
                    />
                    <polygon
                      className="vs-head"
                      points={arrowHeadPoints(tipX, tipY, 0, 0, 0.58)}
                      fill={color}
                      style={{ animationDelay: headDelay }}
                    />
                    <text
                      className={`vs-label ${VECTOR_LABEL_CLASSES[slot]}`}
                      x={tipX + (tipX >= 0 ? 0.55 : -0.55)}
                      y={tipY + (tipY >= 0 ? -0.42 : 0.66)}
                      fontSize={0.86}
                      textAnchor="middle"
                      style={{ animationDelay: `${0.5 + index * 0.12}s` }}
                    >
                      {vector.label}
                    </text>
                    <g
                      className="vs-handle"
                      role="button"
                      tabIndex={0}
                      data-active={activeId === vector.id ? "true" : "false"}
                      aria-label={`${t("Drag vector endpoints")}: ${vector.label}`}
                      style={{ cursor: "grab", animationDelay: `${0.42 + index * 0.12}s` }}
                      onPointerDown={(event) => beginDrag(event, vector.id)}
                      onPointerMove={(event) => {
                        if (draggingRef.current !== vector.id) return;
                        const point = clientToScene(event.clientX, event.clientY);
                        if (point) updateVector(vector.id, point.x, point.y);
                      }}
                      onPointerUp={endDrag}
                      onPointerCancel={endDrag}
                      onKeyDown={(event) => handleKeyDown(event, index)}
                    >
                      <circle className="vs-handle-hit" cx={tipX} cy={tipY} r={1.1} />
                      <circle
                        className="vs-handle-pulse"
                        cx={tipX}
                        cy={tipY}
                        r={0.4}
                        stroke={color}
                      />
                      <circle
                        className="vs-handle-ring"
                        cx={tipX}
                        cy={tipY}
                        r={0.44}
                        stroke={color}
                        style={{ filter: VECTOR_GLOWS[slot] }}
                      />
                      <circle
                        className="vs-handle-core"
                        cx={tipX}
                        cy={tipY}
                        r={0.17}
                        fill={color}
                        style={{ filter: VECTOR_GLOWS[slot] }}
                      />
                    </g>
                  </g>
                );
              })}
            </svg>
          </div>
        </div>

        {/* 读数面板：主指标大号衬线数字，其余指标与坐标收进次级区 */}
        <div className="sc-panel" aria-live="polite">
          {showDot && (
            <div className="sc-metric">
              <span className="sc-metric-k">{t("Dot product")}</span>
              <span className="sc-metric-v sc-gold">{fmtValue(dot)}</span>
            </div>
          )}
          {showAngle && (
            <div className="sc-metric">
              <span className="sc-metric-k">{t("Angle")}</span>
              {showDot ? (
                <span className="sc-metric-v sc-metric-v--sm sc-blue">{fmtValue(angleDeg, 1)}°</span>
              ) : (
                <span className="sc-metric-v sc-blue">{fmtValue(angleDeg, 1)}°</span>
              )}
            </div>
          )}
          {showProjection && projection && (
            <div className="sc-metric">
              <span className="sc-metric-k">{t("Projection")}</span>
              {showDot || showAngle ? (
                <span className="sc-metric-v sc-metric-v--xs sc-teal">
                  {`(${fmtValue(projection.x)}, ${fmtValue(projection.y)})`}
                </span>
              ) : (
                <span className="sc-metric-v sc-metric-v--sm sc-teal">
                  {`(${fmtValue(projection.x)}, ${fmtValue(projection.y)})`}
                </span>
              )}
            </div>
          )}

          <div className="sc-legend">
            {show.has("coordinates") &&
              vectors.map((vector, index) => (
                <span key={vector.id} style={{ fontVariantNumeric: "tabular-nums" }}>
                  <i
                    className="sc-dot"
                    style={{ background: VECTOR_COLORS[index % 4] }}
                  />
                  <b style={{ color: VECTOR_COLORS[index % 4] }}>{vector.label}</b>
                  {` = (${fmtValue(vector.x)}, ${fmtValue(vector.y)})`}
                </span>
              ))}
            {showLength && (
              <span>
                {t("Length")}
                {`: |${first.label}| = ${fmtValue(lenFirst)}, |${second.label}| = ${fmtValue(lenSecond)}`}
              </span>
            )}
          </div>
        </div>
      </div>

      <div className="sc-foot">
        <span>{t("Drag vector endpoints")}</span>
        <button type="button" onClick={reset} className="sc-btn">
          {t("Reset")}
        </button>
      </div>
    </div>
  );
}
