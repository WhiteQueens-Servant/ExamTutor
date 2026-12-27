/** Scene 渲染器共用的纯函数小工具（无副作用，便于保持渲染确定性）。 */

export function clamp(value: number, min: number, max: number): number {
  if (!Number.isFinite(value)) return min;
  return Math.min(Math.max(value, min), max);
}

/** 把数值格式化为固定小数位；非有限值统一显示为 "—"。 */
export function fmtValue(value: number, digits = 2): string {
  if (!Number.isFinite(value)) return "—";
  const rounded = Number(value.toFixed(digits));
  return String(Object.is(rounded, -0) ? 0 : rounded);
}

/**
 * 计算 SVG 坐标系下箭头三角形的 points 字符串（tip 为箭尖，from 为起点）。
 * 传入坐标均为 SVG 坐标（y 轴已翻转）。
 */
export function arrowHeadPoints(
  tipX: number,
  tipY: number,
  fromX: number,
  fromY: number,
  size = 0.45,
): string {
  const dx = tipX - fromX;
  const dy = tipY - fromY;
  const length = Math.hypot(dx, dy);
  if (length < 1e-6) return `${tipX},${tipY} ${tipX},${tipY} ${tipX},${tipY}`;
  const ux = dx / length;
  const uy = dy / length;
  const baseX = tipX - ux * size;
  const baseY = tipY - uy * size;
  const halfWidth = size * 0.5;
  const px = -uy * halfWidth;
  const py = ux * halfWidth;
  return `${tipX},${tipY} ${baseX + px},${baseY + py} ${baseX - px},${baseY - py}`;
}
