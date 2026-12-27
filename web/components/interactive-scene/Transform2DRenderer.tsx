"use client";

import { useEffect, useRef, useState } from "react";
import type { PointerEvent as ReactPointerEvent } from "react";
import { useTranslation } from "react-i18next";

import type { Transform2DScene } from "@/lib/interactive-scene-types";

import { arrowHeadPoints, clamp, fmtValue } from "./svg-utils";

/** 显示坐标系参数：斜投影基向量（数学 x 轴向右下、y 轴向左上），单位为用户坐标。 */
const ORIGIN: [number, number] = [430, 190];
const BASIS_X: [number, number] = [72, 30];
const BASIS_Y: [number, number] = [-33, -48];
const VIEW_W = 720;
const VIEW_H = 360;
const GRID_EXTENT = 3;
/** 后方三层“时空切片”：按景深由远到近排列，营造空间层次（参考 3b1b 的多层叠加）。 */
const SLICES = [
  { dx: -150, dy: -70, scale: 0.68, motion: "tv-parallax", depth: "tv-ghost--far" },
  { dx: -112, dy: -52, scale: 0.78, motion: "tv-parallax--mid", depth: "tv-ghost--mid" },
  { dx: -56, dy: -26, scale: 0.88, motion: "tv-parallax--near", depth: "tv-ghost--near" },
] as const;
const MATRIX_FIELDS: Array<{ key: keyof MatrixState; label: string }> = [
  { key: "a", label: "a" },
  { key: "b", label: "b" },
  { key: "c", label: "c" },
  { key: "d", label: "d" },
];
const BASIS_LABELS = { e1: "e₁", e2: "e₂", origin: "O", image: "Av" };
const TWEEN_MS = 240;

interface MatrixState {
  a: number;
  b: number;
  c: number;
  d: number;
}

function toState(matrix: number[][]): MatrixState {
  return {
    a: Number(matrix?.[0]?.[0] ?? 0),
    b: Number(matrix?.[0]?.[1] ?? 0),
    c: Number(matrix?.[1]?.[0] ?? 0),
    d: Number(matrix?.[1]?.[1] ?? 0),
  };
}

/**
 * 对矩阵四个分量做短促缓动：滑块/重置变化时平面的形变是“长出来”的而不是跳变。
 * 目标值同时用于读数（保持精确），只有几何绘制使用缓动中的中间值。
 */
function useTweenedMatrix(target: MatrixState, duration: number = TWEEN_MS): MatrixState {
  const [current, setCurrent] = useState<MatrixState>(target);
  const currentRef = useRef<MatrixState>(target);
  const rafRef = useRef<number | null>(null);

  useEffect(() => {
    const from = currentRef.current;
    const to = target;
    if (from.a === to.a && from.b === to.b && from.c === to.c && from.d === to.d) return;
    const reduceMotion =
      typeof window === "undefined" ||
      window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;
    // 降级动效时把时长设为 0：首帧即抵达目标值，不额外分支、不在 effect 内同步 setState。
    const effectiveDuration = reduceMotion ? 0 : duration;
    const start = performance.now();
    if (rafRef.current !== null) cancelAnimationFrame(rafRef.current);
    const tick = (now: number) => {
      const progress = effectiveDuration <= 0 ? 1 : Math.min(1, (now - start) / effectiveDuration);
      const eased = 1 - Math.pow(1 - progress, 3);
      const next: MatrixState = {
        a: from.a + (to.a - from.a) * eased,
        b: from.b + (to.b - from.b) * eased,
        c: from.c + (to.c - from.c) * eased,
        d: from.d + (to.d - from.d) * eased,
      };
      currentRef.current = next;
      setCurrent(next);
      rafRef.current = progress < 1 ? requestAnimationFrame(tick) : null;
    };
    rafRef.current = requestAnimationFrame(tick);
    return () => {
      if (rafRef.current !== null) cancelAnimationFrame(rafRef.current);
      rafRef.current = null;
    };
  }, [target, duration]);

  return current;
}

/** 斜投影：平面坐标 (x, y) 以 ox/oy 为原点、bx/by 为基向量映射到 SVG 用户坐标。 */
function project(
  origin: [number, number],
  bx: [number, number],
  by: [number, number],
  x: number,
  y: number,
): [number, number] {
  return [origin[0] + x * bx[0] + y * by[0], origin[1] + x * bx[1] + y * by[1]];
}

function toPoints(points: Array<[number, number]>): string {
  return points.map((p) => `${p[0].toFixed(2)},${p[1].toFixed(2)}`).join(" ");
}

/**
 * 矩阵变换渲染器（舞台视觉版）：斜投影平面 + 三层景深切片，单位方块与基向量的像实时更新；
 * 行列式为正时平面用蓝色、为负（定向翻转）时整片转珊瑚红并闪一下提示。
 * 滑块为原生 range 输入；指针在卡片移动时产生轻微倾斜与切片视差；拖动期间几何由 rAF 缓动。
 */
export default function Transform2DRenderer({ scene }: { scene: Transform2DScene }) {
  const { t } = useTranslation();
  const rootRef = useRef<HTMLDivElement>(null);
  const [matrix, setMatrix] = useState<MatrixState>(() => toState(scene.matrix));
  const animated = useTweenedMatrix(matrix);
  const initialRef = useRef<MatrixState>(matrix);
  // 蓄存“上一次的定向状态 + 翻转次数”，用渲染期派生状态替代 effect 中 setState。
  const [flipState, setFlipState] = useState({ flipped: false, tick: 0 });

  const show = new Set(scene.show ?? ["grid", "basis", "image"]);
  const vector = scene.vector ?? { x: 0, y: 0 };

  // 读数用目标矩阵（精确），绘制用缓动矩阵（顺滑）。
  const determinant = matrix.a * matrix.d - matrix.b * matrix.c;
  const isFlipped = determinant < 0;

  // 行列式刚跨过 0（定向翻转）时触发一次强调脉冲。
  if (flipState.flipped !== isFlipped) {
    setFlipState({ flipped: isFlipped, tick: flipState.tick + 1 });
  }
  const flipTick = flipState.tick;

  /** 指针视差：把归一化坐标写入 CSS 变量，驱动倾斜与切片位移（不触发 React 重渲染）。 */
  const setParallax = (px: number, py: number) => {
    const root = rootRef.current;
    if (!root) return;
    root.style.setProperty("--px", px.toFixed(3));
    root.style.setProperty("--py", py.toFixed(3));
  };

  const handlePointerMove = (event: ReactPointerEvent<HTMLDivElement>) => {
    if (typeof window !== "undefined" && window.matchMedia?.("(prefers-reduced-motion: reduce)").matches) {
      return;
    }
    const root = rootRef.current;
    if (!root) return;
    const rect = root.getBoundingClientRect();
    if (!rect.width || !rect.height) return;
    const px = clamp(((event.clientX - rect.left) / rect.width) * 2 - 1, -1, 1);
    const py = clamp(((event.clientY - rect.top) / rect.height) * 2 - 1, -1, 1);
    setParallax(px, py);
  };

  useEffect(() => {
    setParallax(0, 0);
  }, [scene]);

  const setEntry = (key: keyof MatrixState, value: number) => {
    setMatrix((prev) => ({ ...prev, [key]: value }));
  };

  const reset = () => setMatrix({ ...initialRef.current });

  // 变换后平面的基向量（屏幕坐标）：矩阵列向量 e1→(a,c)、e2→(b,d)。
  const colX: [number, number] = [
    animated.a * BASIS_X[0] + animated.c * BASIS_Y[0],
    animated.a * BASIS_X[1] + animated.c * BASIS_Y[1],
  ];
  const colY: [number, number] = [
    animated.b * BASIS_X[0] + animated.d * BASIS_Y[0],
    animated.b * BASIS_X[1] + animated.d * BASIS_Y[1],
  ];
  const planeCorners = (
    [
      [-GRID_EXTENT, -GRID_EXTENT],
      [GRID_EXTENT, -GRID_EXTENT],
      [GRID_EXTENT, GRID_EXTENT],
      [-GRID_EXTENT, GRID_EXTENT],
    ] as Array<[number, number]>
  ).map(([x, y]) => project(ORIGIN, colX, colY, x, y));

  const squareCorners = (
    [
      [0, 0],
      [1, 0],
      [1, 1],
      [0, 1],
    ] as Array<[number, number]>
  ).map(([x, y]) => project(ORIGIN, colX, colY, x, y));

  const e1Tip = project(ORIGIN, colX, colY, 1, 0);
  const e2Tip = project(ORIGIN, colX, colY, 0, 1);
  const imagePoint = project(ORIGIN, colX, colY, vector.x, vector.y);

  const imageCoords = {
    x: matrix.a * vector.x + matrix.b * vector.y,
    y: matrix.c * vector.x + matrix.d * vector.y,
  };

  // 变换后平面上的网格线（裁剪在该平面多边形内）。
  const gridLines = [];
  for (let k = -GRID_EXTENT; k <= GRID_EXTENT; k += 1) {
    const axis = k === 0;
    const p1 = project(ORIGIN, colX, colY, k, -GRID_EXTENT);
    const p2 = project(ORIGIN, colX, colY, k, GRID_EXTENT);
    const q1 = project(ORIGIN, colX, colY, -GRID_EXTENT, k);
    const q2 = project(ORIGIN, colX, colY, GRID_EXTENT, k);
    gridLines.push(
      <line
        key={`gx-${k}`}
        className={axis ? "tv-grid tv-grid--axis" : "tv-grid"}
        x1={p1[0]}
        y1={p1[1]}
        x2={p2[0]}
        y2={p2[1]}
      />,
      <line
        key={`gy-${k}`}
        className={axis ? "tv-grid tv-grid--axis" : "tv-grid"}
        x1={q1[0]}
        y1={q1[1]}
        x2={q2[0]}
        y2={q2[1]}
      />,
    );
  }

  return (
    <div ref={rootRef} onPointerMove={handlePointerMove} onPointerLeave={() => setParallax(0, 0)}>
      <div className="sc-layout sc-layout--side-wide">
        <div className={`sc-tilt-wrap tv-svg-wrap`}>
          <div className="sc-tilt">
            <svg
              viewBox={`0 0 ${VIEW_W} ${VIEW_H}`}
              role="group"
              aria-label={scene.title}
              className={`sc-svg tv-scene${isFlipped ? " is-flipped" : ""}`}
            >
              <title>{scene.title}</title>
              <defs>
                <radialGradient id="tv-floor-glow" cx="50%" cy="50%" r="50%">
                  <stop offset="0%" style={{ stopColor: "var(--sc-floor-glow)", stopOpacity: 1 }} />
                  <stop offset="100%" style={{ stopColor: "var(--sc-floor-glow)", stopOpacity: 0 }} />
                </radialGradient>
                <clipPath id="tv-plane-clip">
                  <polygon points={toPoints(planeCorners)} />
                </clipPath>
              </defs>

              <ellipse className="tv-floor" cx={400} cy={322} rx={280} ry={30} fill="url(#tv-floor-glow)" />

              {/* 景深切片：外层做视差位移，内层做入场动画 */}
              {SLICES.map((slice) => {
                const origin: [number, number] = [ORIGIN[0] + slice.dx, ORIGIN[1] + slice.dy];
                const bx: [number, number] = [BASIS_X[0] * slice.scale, BASIS_X[1] * slice.scale];
                const by: [number, number] = [BASIS_Y[0] * slice.scale, BASIS_Y[1] * slice.scale];
                const corners = (
                  [
                    [-2.9, -2.9],
                    [2.9, -2.9],
                    [2.9, 2.9],
                    [-2.9, 2.9],
                  ] as Array<[number, number]>
                ).map(([x, y]) => project(origin, bx, by, x, y));
                const lines = [];
                for (let k = -2; k <= 2; k += 1) {
                  const p1 = project(origin, bx, by, k, -2.9);
                  const p2 = project(origin, bx, by, k, 2.9);
                  const q1 = project(origin, bx, by, -2.9, k);
                  const q2 = project(origin, bx, by, 2.9, k);
                  lines.push(
                    <line
                      key={`sx-${k}`}
                      className="tv-ghost-grid"
                      x1={p1[0]}
                      y1={p1[1]}
                      x2={p2[0]}
                      y2={p2[1]}
                    />,
                    <line
                      key={`sy-${k}`}
                      className="tv-ghost-grid"
                      x1={q1[0]}
                      y1={q1[1]}
                      x2={q2[0]}
                      y2={q2[1]}
                    />,
                  );
                }
                return (
                  <g key={slice.depth} className={slice.motion}>
                    <g className={`tv-ghost ${slice.depth}`}>
                      <polygon className="tv-ghost-plane" points={toPoints(corners)} />
                      {lines}
                    </g>
                  </g>
                );
              })}

              {/* 变换后的平面 */}
              <g className="tv-front">
                <polygon className="tv-plane" points={toPoints(planeCorners)} />
                {show.has("grid") && (
                  <g clipPath="url(#tv-plane-clip)">{gridLines}</g>
                )}
                <polygon className="tv-square" points={toPoints(squareCorners)} />

                {show.has("basis") && (
                  <g>
                    <line
                      className="tv-axis-line tv-axis-line--e1"
                      x1={ORIGIN[0]}
                      y1={ORIGIN[1]}
                      x2={e1Tip[0]}
                      y2={e1Tip[1]}
                      strokeWidth={2.6}
                    />
                    <polygon
                      className="vs-head"
                      points={arrowHeadPoints(e1Tip[0], e1Tip[1], ORIGIN[0], ORIGIN[1], 12)}
                      fill="var(--sc-teal)"
                    />
                    <line
                      className="tv-axis-line tv-axis-line--e2"
                      x1={ORIGIN[0]}
                      y1={ORIGIN[1]}
                      x2={e2Tip[0]}
                      y2={e2Tip[1]}
                      strokeWidth={2.6}
                    />
                    <polygon
                      className="vs-head"
                      points={arrowHeadPoints(e2Tip[0], e2Tip[1], ORIGIN[0], ORIGIN[1], 12)}
                      fill="var(--sc-coral)"
                    />
                    <text
                      className="tv-label tv-label--e1"
                      x={e1Tip[0] + 8}
                      y={e1Tip[1] + 22}
                      fontSize={18}
                    >
                      {BASIS_LABELS.e1}
                    </text>
                    <text
                      className="tv-label tv-label--e2"
                      x={e2Tip[0] - 28}
                      y={e2Tip[1] - 8}
                      fontSize={18}
                    >
                      {BASIS_LABELS.e2}
                    </text>
                  </g>
                )}

                {show.has("image") && (
                  <g>
                    <line
                      className="tv-axis-line tv-axis-line--v"
                      x1={ORIGIN[0]}
                      y1={ORIGIN[1]}
                      x2={imagePoint[0]}
                      y2={imagePoint[1]}
                      strokeWidth={2.6}
                    />
                    <polygon
                      className="vs-head"
                      points={arrowHeadPoints(
                        imagePoint[0],
                        imagePoint[1],
                        ORIGIN[0],
                        ORIGIN[1],
                        12,
                      )}
                      fill="var(--sc-gold)"
                    />
                    <text
                      className="tv-label tv-label--v"
                      x={imagePoint[0] + 12}
                      y={imagePoint[1] - 10}
                      fontSize={18}
                    >
                      {BASIS_LABELS.image}
                    </text>
                  </g>
                )}

                <text
                  className="tv-label tv-label--muted"
                  x={ORIGIN[0] - 10}
                  y={ORIGIN[1] + 18}
                  fontSize={12}
                >
                  {BASIS_LABELS.origin}
                </text>
              </g>

              {/* 左上角矩阵读数：与滑块同源，帮助把符号和几何对应起来 */}
              <text className="tv-matrix-text" x={22} y={34}>
                {`A = [ ${fmtValue(matrix.a, 2)}  ${fmtValue(matrix.b, 2)} ]`}
              </text>
              <text className="tv-matrix-text" x={22} y={52}>
                {`    [ ${fmtValue(matrix.c, 2)}  ${fmtValue(matrix.d, 2)} ]`}
              </text>
            </svg>
          </div>
        </div>

        <div className="sc-panel" aria-live="polite">
          <div
            key={`det-${flipTick}`}
            className={`sc-metric${flipTick > 0 ? " tv-det-flash" : ""}`}
          >
            <span className="sc-metric-k">{t("Determinant")}</span>
            <span className={`sc-metric-v ${isFlipped ? "sc-coral" : "sc-gold"}`}>
              {fmtValue(determinant)}
            </span>
          </div>
          {isFlipped && (
            <span className="tv-flip-note">{t("Orientation flipped (det < 0)")}</span>
          )}

          <div className="sc-metric">
            <span className="sc-metric-k" style={{ textTransform: "none", letterSpacing: 0 }}>
              {`${BASIS_LABELS.image} = A · v`}
            </span>
            <span className="sc-metric-v sc-metric-v--xs sc-blue">
              {`(${fmtValue(imageCoords.x)}, ${fmtValue(imageCoords.y)})`}
            </span>
          </div>

          <div className="sc-legend">
            <span>
              <i className="sc-dot" style={{ background: "var(--sc-teal)" }} />
              {`e₁ → (${fmtValue(matrix.a, 1)}, ${fmtValue(matrix.c, 1)})`}
            </span>
            <span>
              <i className="sc-dot" style={{ background: "var(--sc-coral)" }} />
              {`e₂ → (${fmtValue(matrix.b, 1)}, ${fmtValue(matrix.d, 1)})`}
            </span>
            <span>
              <i className="sc-dot" style={{ background: "var(--sc-gold)" }} />
              {`v = (${fmtValue(vector.x, 1)}, ${fmtValue(vector.y, 1)})`}
            </span>
          </div>
        </div>
      </div>

      {/* 矩阵四元素滑块：原生 range 输入框，键盘/触屏均可用 */}
      <div className="tv-sliders">
        {MATRIX_FIELDS.map(({ key, label }) => (
          <label key={key} className="tv-slider">
            <span className="tv-slider-name">{label}</span>
            <input
              type="range"
              min={-3}
              max={3}
              step={0.1}
              value={matrix[key]}
              aria-label={`${t("Matrix entries")} ${label}`}
              onChange={(event) => setEntry(key, Number(event.target.value))}
            />
            <span className="tv-slider-value">{fmtValue(matrix[key], 1)}</span>
          </label>
        ))}
      </div>

      <div className="sc-foot">
        <span>{t("Drag sliders to change the matrix")}</span>
        <button type="button" onClick={reset} className="sc-btn">
          {t("Reset")}
        </button>
      </div>
    </div>
  );
}
