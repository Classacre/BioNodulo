import { useEffect, useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';
import type { TFunction } from 'i18next';

/** Live telemetry for an in-flight (or just-finished) AI workflow build. */
export interface DoiTelemetry {
  active: boolean;
  result: 'idle' | 'running' | 'succeeded' | 'failed' | 'cancelled';
  /** Stage lines, oldest first; the final line can be active or failed. */
  lines: string[];
  /** Sanitized model label currently answering (e.g. "glm-5.2"), or null. */
  model: string | null;
  /** Accumulated reasoning text from the model, when the backend streams it. */
  thinking: string;
  inputTokens: number;
  outputTokens: number;
  /** Epoch ms when the analysis call started (for tok/s), or null. */
  startedAt: number | null;
}

export const EMPTY_DOI_TELEMETRY: DoiTelemetry = {
  active: false,
  result: 'idle',
  lines: [],
  model: null,
  thinking: '',
  inputTokens: 0,
  outputTokens: 0,
  startedAt: null,
};

/** Whether there is a build to show: one running, or the lines of the last one. */
export function hasDoiActivity(doi: DoiTelemetry | undefined): doi is DoiTelemetry {
  return Boolean(doi && (doi.active || doi.lines.length > 0));
}

function doiTitle(doi: DoiTelemetry, t: TFunction): string {
  if (doi.result === 'failed') return t('doiFlow.islandTitleFailed');
  if (doi.result === 'cancelled') return t('doiFlow.islandTitleCancelled');
  return doi.active ? t('doiFlow.islandTitleActive') : t('doiFlow.islandTitleDone');
}

/** The build's newest stage, in the peek card. */
export function DoiPeek({ doi }: { doi: DoiTelemetry }) {
  const { t } = useTranslation();
  const lastLine = doi.lines.length > 0 ? doi.lines[doi.lines.length - 1] : '';
  return (
    <>
      <span className={`island-peek-title${doi.result === 'failed' ? ' is-failed' : ''}`}>{doiTitle(doi, t)}</span>
      {doi.model && <span className="island-chip">{doi.model}</span>}
      <span className="island-peek-line">{lastLine || t('doiFlow.islandWorking')}</span>
    </>
  );
}

/** Every stage of the build, its model and token rate, and the model's reasoning as it streams. */
export function DoiTelemetryPanel({ doi }: { doi: DoiTelemetry }) {
  const { t } = useTranslation();
  const failed = doi.result === 'failed';
  const cancelled = doi.result === 'cancelled';

  // Token rate needs a ticking clock while the build is active.
  const [, setTick] = useState(0);
  useEffect(() => {
    if (!doi.active) return;
    const timer = setInterval(() => setTick((n) => n + 1), 500);
    return () => clearInterval(timer);
  }, [doi.active]);

  // Auto-scroll the thinking log as reasoning streams in.
  const thinkingRef = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const el = thinkingRef.current;
    if (el) el.scrollTop = el.scrollHeight;
  }, [doi.thinking]);

  const tps = doi.startedAt && doi.outputTokens > 0
    ? doi.outputTokens / Math.max(0.5, (Date.now() - doi.startedAt) / 1000)
    : null;

  return (
    <div className="workflow-stats-doi">
      <div className="workflow-stats-doi-header">
        <span className={`workflow-stats-doi-title${failed ? ' is-failed' : ''}`}>{doiTitle(doi, t)}</span>
        {doi.model && <span className="workflow-stats-chip">{doi.model}</span>}
        {(doi.outputTokens > 0 || doi.inputTokens > 0) && (
          <span className="workflow-stats-chip">
            {doi.outputTokens.toLocaleString()} tok
            {tps ? ` · ${tps.toFixed(0)} tok/s` : ''}
          </span>
        )}
      </div>
      <div className="workflow-stats-doi-lines">
        {doi.lines.map((line, i) => {
          const isLast = i === doi.lines.length - 1;
          const current = isLast && (doi.active || failed || cancelled);
          return (
            <div key={`${i}-${line}`} className={`workflow-stats-doi-row${current ? ' is-current' : ''}`}>
              <span className={`workflow-stats-doi-mark${isLast && failed ? ' is-failed' : ''}`}>
                {isLast && failed ? '✕' : isLast && cancelled ? '—' : isLast && doi.active ? '●' : '✓'}
              </span>
              <span>{line}</span>
            </div>
          );
        })}
      </div>
      {doi.thinking && (
        <div className="workflow-stats-thinking" ref={thinkingRef}>
          {doi.thinking}
        </div>
      )}
    </div>
  );
}
