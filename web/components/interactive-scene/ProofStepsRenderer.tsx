"use client";

import { useState } from "react";
import { useTranslation } from "react-i18next";

import MarkdownRenderer from "@/components/common/MarkdownRenderer";
import type { ProofStepsScene } from "@/lib/interactive-scene-types";

/**
 * 推导步骤渲染器：默认只显示第 1 步，点击“下一步”逐级展开（上限为 steps.length）。
 * 步骤正文走现有 MarkdownRenderer（显式 allowHtml={false} + enableMath），公式用 KaTeX 排版。
 */
export default function ProofStepsRenderer({ scene }: { scene: ProofStepsScene }) {
  const { t } = useTranslation();
  const steps = Array.isArray(scene.steps) ? scene.steps : [];
  const total = steps.length;
  const [requested, setRequested] = useState(1);
  const visible = Math.min(Math.max(requested, 1), Math.max(total, 1));
  const done = visible >= total;

  return (
    <div>
      <ol className="space-y-2">
        {steps.slice(0, visible).map((step, index) => (
          <li
            key={`${index}-${step.title}`}
            className="rounded-lg border border-[var(--border)] px-3 py-2"
          >
            <div className="flex items-start gap-2">
              <span className="mt-0.5 inline-flex h-5 w-5 shrink-0 items-center justify-center rounded-full border border-[var(--border)] text-[11px] font-medium tabular-nums text-[var(--muted-foreground)]">
                {index + 1}
              </span>
              <div className="min-w-0 flex-1">
                <p className="text-[13px] font-medium text-[var(--foreground)]">
                  {step.title}
                </p>
                <div className="mt-1 text-[13px] text-[var(--foreground)]">
                  <MarkdownRenderer
                    content={step.body}
                    variant="compact"
                    enableMath
                    allowHtml={false}
                  />
                </div>
              </div>
            </div>
          </li>
        ))}
      </ol>

      {done && scene.takeaway ? (
        <p className="mt-2.5 border-l-2 border-[var(--foreground)] pl-2.5 text-xs text-[var(--foreground)]">
          {scene.takeaway}
        </p>
      ) : null}

      <div className="mt-3 flex items-center gap-2">
        <button
          type="button"
          disabled={visible <= 1}
          onClick={() => setRequested(Math.max(1, visible - 1))}
          className="rounded-md border border-[var(--border)] px-2.5 py-1 text-[11px] font-medium text-[var(--muted-foreground)] transition-colors hover:text-[var(--foreground)] disabled:cursor-not-allowed disabled:opacity-40"
        >
          {t("Previous step")}
        </button>
        <button
          type="button"
          disabled={done}
          onClick={() => setRequested(Math.min(total, visible + 1))}
          className="rounded-md border border-[var(--border)] px-2.5 py-1 text-[11px] font-medium text-[var(--muted-foreground)] transition-colors hover:text-[var(--foreground)] disabled:cursor-not-allowed disabled:opacity-40"
        >
          {t("Next step")}
        </button>
        <span className="ml-auto text-[11px] tabular-nums text-[var(--muted-foreground)]">
          {t("Step")} {visible} / {total}
        </span>
      </div>

      {!done ? (
        <p className="mt-1.5 text-[11px] text-[var(--muted-foreground)]">
          {t("Click next step to reveal the derivation")}
        </p>
      ) : null}
    </div>
  );
}
