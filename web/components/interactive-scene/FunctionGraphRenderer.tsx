"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import type { PointerEvent as ReactPointerEvent } from "react";
import { useTranslation } from "react-i18next";

import type { FunctionGraphScene } from "@/lib/interactive-scene-types";

import { compileExpression } from "./expression";
import { clamp, fmtValue } from "./svg-utils";

const CANVAS_HEIGHT = 260;
const PADDING = { left: 40, right: 14, top: 14, bottom: 26 };
const CURVE_COLORS = ["#0f766e", "#b45309", "#6d28d9"];
const PAPER = "#fbfaf6";
const GRID = "#e9e4d8";
const AXIS = "#8a8474";
const MUTED = "#7a7466";

interface CompiledCurve {
  id: string;
  label: string;
  color: string;
  evaluate: ((vars: Record<string, number>) => number) | null;
}

function niceStep(span: number, targetTicks: number): number {
  if (!Number.isFinite(span) || span <= 0) return 1;
  const raw = span / Math.max(targetTicks, 1);
  const power = Math.pow(10, Math.floor(Math.log10(raw)));
  const fraction = raw / power;
  const multiplier = fraction >= 5 ? 10 : fraction >= 2 ? 5 : fraction >= 1 ? 2 : 1;
  return multiplier * power;
}

/**
 * 函数图像渲染器：Canvas 2D 采样 300+ 点并实时重绘；参数滑块改变时本地即时重新采样，
 * 鼠标/触屏在图上移动时显示竖线与各曲线函数值。所有表达式求值走白名单求值器，不用 eval。
 */
export default function FunctionGraphRenderer({ scene }: { scene: FunctionGraphScene }) {
  const { t } = useTranslation();
  const containerRef = useRef<HTMLDivElement>(null);
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const params = useMemo(() => scene.parameters ?? [], [scene.parameters]);

  const [paramValues, setParamValues] = useState<Record<string, number>>(() =>
    Object.fromEntries(params.map((param) => [param.name, param.value])),
  );
  // 悬浮点在数学坐标系里的 x；null 表示指针不在图上。
  const [hoverX, setHoverX] = useState<number | null>(null);

  const initialValues = useRef<Record<string, number>>(
    Object.fromEntries(params.map((param) => [param.name, param.value])),
  );

  // 定义域做防御性兜底：后端已校验，但载荷异常时仍保证画布不崩。
  const domain = Array.isArray(scene.domain) ? scene.domain : [];
  const xmin = Number.isFinite(domain[0]) ? Number(domain[0]) : -6.4;
  const rawXmax = Number.isFinite(domain[1]) ? Number(domain[1]) : 6.4;
  const xmax = rawXmax > xmin + 1e-6 ? rawXmax : xmin + 1;

  const compiled = useMemo<CompiledCurve[]>(
    () =>
      (scene.functions ?? []).map((curve, index) => {
        const color = CURVE_COLORS[index % CURVE_COLORS.length];
        try {
          return {
            id: curve.id,
            label: curve.label || curve.id,
            color,
            evaluate: compileExpression(curve.expr, ["x", ...params.map((p) => p.name)]),
          };
        } catch {
          // 编译失败（理论与后端校验矛盾的极端情况）只让该条曲线不可绘制，不影响其它曲线。
          return { id: curve.id, label: curve.label || curve.id, color, evaluate: null };
        }
      }),
    [scene.functions, params],
  );

  /** 在给定 x（及当前参数）下计算每条曲线的值；非有限结果返回 null。 */
  const valuesAt = useCallback(
    (x: number): Array<number | null> =>
      compiled.map((curve) => {
        if (!curve.evaluate) return null;
        try {
          const value = curve.evaluate({ ...paramValues, x });
          return Number.isFinite(value) ? value : null;
        } catch {
          return null;
        }
      }),
    [compiled, paramValues],
  );

  const draw = useCallback(() => {
    const canvas = canvasRef.current;
    const container = containerRef.current;
    if (!canvas || !container) return;
    const ctx = canvas.getContext("2d");
    if (!ctx) return;

    const cssWidth = Math.max(Math.round(container.clientWidth), 260);
    const dpr =
      typeof window !== "undefined" ? Math.min(window.devicePixelRatio || 1, 2) : 1;
    const pixelWidth = Math.round(cssWidth * dpr);
    const pixelHeight = Math.round(CANVAS_HEIGHT * dpr);
    if (canvas.width !== pixelWidth || canvas.height !== pixelHeight) {
      canvas.width = pixelWidth;
      canvas.height = pixelHeight;
    }
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.fillStyle = PAPER;
    ctx.fillRect(0, 0, cssWidth, CANVAS_HEIGHT);

    const plotWidth = Math.max(cssWidth - PADDING.left - PADDING.right, 20);
    const plotHeight = CANVAS_HEIGHT - PADDING.top - PADDING.bottom;

    // ---- 1. 采样并确定纵轴范围 ------------------------------------------
    const sampleCount = clamp(Math.round(plotWidth / 1.5), 120, 420);
    const samplesPerCurve = compiled.map((curve) => {
      const points: Array<{ x: number; value: number }> = [];
      if (!curve.evaluate) return points;
      for (let index = 0; index <= sampleCount; index += 1) {
        const x = xmin + ((xmax - xmin) * index) / sampleCount;
        let value = Number.NaN;
        try {
          value = curve.evaluate({ ...paramValues, x });
        } catch {
          value = Number.NaN;
        }
        points.push({ x, value });
      }
      return points;
    });

    const finiteValues = samplesPerCurve
      .flatMap((points) => points.map((point) => point.value))
      .filter((value) => Number.isFinite(value));
    let ymin = -1;
    let ymax = 1;
    if (finiteValues.length > 0) {
      // 过滤掉 tan 渐近线附近的极大值，避免整张图被压成一条线。
      const bounded = finiteValues.filter((value) => Math.abs(value) <= 20);
      const pool = bounded.length > 0 ? bounded : finiteValues;
      let low = Math.min(...pool);
      let high = Math.max(...pool);
      if (high - low < 1e-6) {
        low -= 1;
        high += 1;
      }
      const pad = (high - low) * 0.12;
      low -= pad;
      high += pad;
      if (low > 0) low = 0;
      if (high < 0) high = 0;
      ymin = low;
      ymax = high;
    }
    const yspan = ymax - ymin;

    const toPx = (x: number) =>
      PADDING.left + ((x - xmin) / (xmax - xmin)) * plotWidth;
    const toPy = (value: number) =>
      PADDING.top + (1 - (value - ymin) / yspan) * plotHeight;

    // ---- 2. 网格与刻度 --------------------------------------------------
    const xStep = niceStep(xmax - xmin, Math.max(4, Math.floor(plotWidth / 70)));
    const yStep = niceStep(yspan, Math.max(3, Math.floor(plotHeight / 46)));
    ctx.lineWidth = 1;
    ctx.font = "11px ui-sans-serif, system-ui, sans-serif";
    ctx.fillStyle = MUTED;

    ctx.strokeStyle = GRID;
    for (let x = Math.ceil(xmin / xStep) * xStep; x <= xmax + 1e-9; x += xStep) {
      const px = Math.round(toPx(x)) + 0.5;
      ctx.beginPath();
      ctx.moveTo(px, PADDING.top);
      ctx.lineTo(px, PADDING.top + plotHeight);
      ctx.stroke();
    }
    for (let y = Math.ceil(ymin / yStep) * yStep; y <= ymax + 1e-9; y += yStep) {
      const py = Math.round(toPy(y)) + 0.5;
      ctx.beginPath();
      ctx.moveTo(PADDING.left, py);
      ctx.lineTo(PADDING.left + plotWidth, py);
      ctx.stroke();
    }

    // 坐标轴（若 0 落在范围内）
    ctx.strokeStyle = AXIS;
    ctx.lineWidth = 1.2;
    if (xmin <= 0 && xmax >= 0) {
      const px = Math.round(toPx(0)) + 0.5;
      ctx.beginPath();
      ctx.moveTo(px, PADDING.top);
      ctx.lineTo(px, PADDING.top + plotHeight);
      ctx.stroke();
    }
    if (ymin <= 0 && ymax >= 0) {
      const py = Math.round(toPy(0)) + 0.5;
      ctx.beginPath();
      ctx.moveTo(PADDING.left, py);
      ctx.lineTo(PADDING.left + plotWidth, py);
      ctx.stroke();
    }

    // x 轴刻度文字（底部）
    ctx.textAlign = "center";
    ctx.textBaseline = "top";
    for (let x = Math.ceil(xmin / xStep) * xStep; x <= xmax + 1e-9; x += xStep) {
      if (Math.abs(x) < 1e-9 && yspan > 0 && ymin <= 0 && ymax >= 0) continue;
      ctx.fillText(fmtValue(x, xStep < 1 ? 1 : 0), toPx(x), PADDING.top + plotHeight + 6);
    }
    // y 轴刻度文字（左侧）
    ctx.textAlign = "right";
    ctx.textBaseline = "middle";
    for (let y = Math.ceil(ymin / yStep) * yStep; y <= ymax + 1e-9; y += yStep) {
      if (Math.abs(y) < 1e-9) continue;
      ctx.fillText(fmtValue(y, yStep < 1 ? 1 : 0), PADDING.left - 6, toPy(y));
    }

    // ---- 3. 曲线（裁剪在绘图区内） --------------------------------------
    ctx.save();
    ctx.beginPath();
    ctx.rect(PADDING.left, PADDING.top, plotWidth, plotHeight);
    ctx.clip();
    compiled.forEach((curve, curveIndex) => {
      if (!curve.evaluate) return;
      const points = samplesPerCurve[curveIndex];
      ctx.strokeStyle = curve.color;
      ctx.lineWidth = 2;
      ctx.lineJoin = "round";
      ctx.lineCap = "round";
      ctx.beginPath();
      let drawing = false;
      let previousValue: number | null = null;
      const jumpLimit = Math.max(yspan * 2.5, 8);
      for (const point of points) {
        const value = point.value;
        // 非有限、超出可视范围太多、或相邻采样突变（渐近线）时断线。
        if (!Number.isFinite(value) || Math.abs(value) > Math.max(Math.abs(ymin), Math.abs(ymax)) * 5 + 10) {
          drawing = false;
          previousValue = null;
          continue;
        }
        if (previousValue !== null && Math.abs(value - previousValue) > jumpLimit) {
          drawing = false;
        }
        const px = toPx(point.x);
        const py = toPy(value);
        if (!drawing) {
          ctx.moveTo(px, py);
          drawing = true;
        } else {
          ctx.lineTo(px, py);
        }
        previousValue = value;
      }
      ctx.stroke();
    });

    // ---- 4. 悬浮竖线与点 ------------------------------------------------
    if (hoverX !== null) {
      const px = toPx(hoverX);
      ctx.strokeStyle = MUTED;
      ctx.lineWidth = 1;
      ctx.setLineDash([4, 4]);
      ctx.beginPath();
      ctx.moveTo(px, PADDING.top);
      ctx.lineTo(px, PADDING.top + plotHeight);
      ctx.stroke();
      ctx.setLineDash([]);
      const hoverValues = valuesAt(hoverX);
      hoverValues.forEach((value, index) => {
        if (value === null || value < ymin || value > ymax) return;
        ctx.fillStyle = CURVE_COLORS[index % CURVE_COLORS.length];
        ctx.beginPath();
        ctx.arc(px, toPy(value), 3.5, 0, Math.PI * 2);
        ctx.fill();
      });
    }
    ctx.restore();
  }, [compiled, paramValues, hoverX, xmin, xmax, valuesAt]);

  // 参数或悬浮点变化时重绘。
  useEffect(() => {
    draw();
  }, [draw]);

  // 容器宽度变化（侧栏展开、窗口缩放）时重绘，保证 Canvas 像素尺寸与 CSS 尺寸一致。
  useEffect(() => {
    const container = containerRef.current;
    if (!container || typeof ResizeObserver === "undefined") return;
    const observer = new ResizeObserver(() => draw());
    observer.observe(container);
    return () => observer.disconnect();
  }, [draw]);

  const handlePointerMove = (event: ReactPointerEvent<HTMLCanvasElement>) => {
    const rect = event.currentTarget.getBoundingClientRect();
    if (!rect.width || !rect.height) return;
    const cssX = event.clientX - rect.left;
    const plotWidth = Math.max(rect.width - PADDING.left - PADDING.right, 1);
    const ratio = (cssX - PADDING.left) / plotWidth;
    if (ratio < -0.02 || ratio > 1.02) {
      setHoverX(null);
      return;
    }
    const clamped = clamp(ratio, 0, 1);
    setHoverX(xmin + clamped * (xmax - xmin));
  };

  const hoverValues = hoverX !== null ? valuesAt(hoverX) : null;
  const hasCompileError = compiled.some((curve) => !curve.evaluate);

  const handleReset = () => {
    setParamValues({ ...initialValues.current });
    setHoverX(null);
  };

  return (
    <div>
      <div ref={containerRef} className="w-full">
        <canvas
          ref={canvasRef}
          role="img"
          aria-label={scene.title}
          style={{ width: "100%", height: CANVAS_HEIGHT }}
          className="block cursor-crosshair rounded-lg border border-[#e4ded1]"
          onPointerMove={handlePointerMove}
          onPointerDown={handlePointerMove}
          onPointerLeave={() => setHoverX(null)}
        />
      </div>

      <div
        className="mt-2 flex min-h-[20px] flex-wrap items-center gap-x-4 gap-y-1 text-xs text-[var(--muted-foreground)]"
        aria-live="polite"
      >
        {hoverX !== null && hoverValues ? (
          <>
            <span className="tabular-nums">{`x = ${fmtValue(hoverX)}`}</span>
            {compiled.map((curve, index) => (
              <span key={curve.id} className="tabular-nums">
                <span
                  className="font-medium"
                  style={{ color: CURVE_COLORS[index % CURVE_COLORS.length] }}
                >
                  {`${curve.label}(x)`}
                </span>
                {` = ${fmtValue(hoverValues[index] ?? Number.NaN)}`}
              </span>
            ))}
          </>
        ) : (
          <span>{t("Hover the graph to read values")}</span>
        )}
      </div>

      {params.length > 0 && (
        <div className="mt-2 grid gap-2 sm:grid-cols-2">
          {params.map((param) => {
            const current = paramValues[param.name] ?? param.value;
            return (
              <label
                key={param.name}
                className="flex items-center gap-2 text-xs text-[var(--foreground)]"
              >
                <span className="w-5 shrink-0 font-medium">{param.label}</span>
                <input
                  type="range"
                  min={param.min}
                  max={param.max}
                  step={param.step}
                  value={current}
                  aria-label={`${t("Parameter")} ${param.label}`}
                  onChange={(event) =>
                    setParamValues((prev) => ({
                      ...prev,
                      [param.name]: Number(event.target.value),
                    }))
                  }
                  className="h-1.5 min-w-0 flex-1 accent-[var(--foreground)]"
                />
                <span className="w-10 shrink-0 text-right text-[11px] tabular-nums text-[var(--muted-foreground)]">
                  {fmtValue(current)}
                </span>
              </label>
            );
          })}
        </div>
      )}

      <div className="mt-1.5 flex items-center justify-between gap-2 text-[11px] text-[var(--muted-foreground)]">
        <span>
          {hasCompileError ? t("Invalid scene") : t("Hover the graph to read values")}
        </span>
        <button
          type="button"
          onClick={handleReset}
          className="rounded-md border border-[var(--border)] px-2 py-0.5 text-[11px] text-[var(--muted-foreground)] transition-colors hover:text-[var(--foreground)]"
        >
          {t("Reset")}
        </button>
      </div>
    </div>
  );
}
