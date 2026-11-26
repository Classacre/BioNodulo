// What the last run produced, shown on the node under its parameters: short
// values as "name  value" rows, files as chips, or the failure reason with a
// way to the node's log. Takes no space when there is nothing to show. The
// inspector's Run tab lists the same rows, all of them.

import { memo, useState } from 'react';
import { useAtomValue, useSetAtom } from 'jotai';
import { useTranslation } from 'react-i18next';
import { htmlPreviewStateAtom, openLightboxAtom } from '../../state/lightboxAtoms';
import { appPath } from '../../utils/appBase';
import { previewKindForPath } from '../../utils/nodePreview';
import { paramLabel } from '../../utils/paramLabels';
import type { NodeOutputValue } from '../../types';
import {
  classifyOutput,
  fileName,
  firstLine,
  nodeLogsTargetAtom,
  nodeResultAtomFamily,
  outputText,
  previewForOutput,
  type NodeResult,
} from './runResults';

/** Output rows shown on the node before "+N more". */
export const VISIBLE_OUTPUTS = 3;

/**
 * A value as the row shows it: a number with a long fraction is rounded (to
 * three decimals, or four significant digits below 1) in the language's own
 * way; the hover and Copy keep it whole.
 */
export function shownOutputValue(value: NodeOutputValue, language: string): string {
  if (typeof value !== 'number' || !Number.isFinite(value) || Number.isInteger(value)) return outputText(value);
  const options: Intl.NumberFormatOptions = Math.abs(value) >= 1
    ? { maximumFractionDigits: 3, useGrouping: false }
    : { maximumSignificantDigits: 4, useGrouping: false };
  return new Intl.NumberFormat(language, options).format(value);
}

function copyText(text: string): void {
  void navigator.clipboard?.writeText(text).catch(() => {});
}

function useCopied(): [string | null, (key: string, text: string) => void] {
  const [copied, setCopied] = useState<string | null>(null);
  return [copied, (key, text) => {
    copyText(text);
    setCopied(key);
    window.setTimeout(() => setCopied(current => current === key ? null : current), 1200);
  }];
}

function OutputRow({ nodeId, name, value, result, nodePaths, copied, onCopy }: {
  nodeId: string;
  name: string;
  value: NodeOutputValue;
  result: NodeResult;
  /** Every file output of the node, to tell which one its preview shows. */
  nodePaths: readonly string[];
  copied: boolean;
  onCopy: (key: string, text: string) => void;
}) {
  const { t, i18n } = useTranslation();
  const openLightbox = useSetAtom(openLightboxAtom);
  const setHtmlPreview = useSetAtom(htmlPreviewStateAtom);
  const text = outputText(value);
  // Named as the node names its output port.
  const label = paramLabel(name);

  if (classifyOutput(value) === 'path') {
    const file = fileName(text);
    const preview = previewForOutput(text, result.previewPath, nodePaths);
    const open = () => {
      if (!preview) {
        onCopy(name, text);
        return;
      }
      const src = appPath(`/api/previews/${result.runId}/${nodeId}?path=${encodeURIComponent(preview)}`);
      const filename = fileName(preview);
      if (previewKindForPath(preview) === 'image') openLightbox({ images: [{ src, alt: filename, filename }], index: 0 });
      else setHtmlPreview({ src, filename });
    };
    return (
      <div className="node-run-output is-path">
        <span className="node-run-output-name" title={label}>{label}</span>
        <button
          type="button"
          className="node-run-output-chip nodrag"
          title={preview ? t('runFeedback.openPreview', { path: text }) : t('runFeedback.copyPath', { path: text })}
          onClick={open}
        >
          {copied ? t('runFeedback.copied') : file}
        </button>
      </div>
    );
  }

  return (
    <button
      type="button"
      className="node-run-output nodrag"
      aria-label={t('runFeedback.copyNamedValue', { name: label })}
      onClick={() => onCopy(name, text)}
    >
      {/* Each part says itself in full under the pointer: a cut name its name, a cut value its value. */}
      <span className="node-run-output-name" title={label}>{label}</span>
      <span className="node-run-output-value" title={text}>{copied ? t('runFeedback.copied') : shownOutputValue(value, i18n.language)}</span>
    </button>
  );
}

/**
 * The outputs of a finished node as rows and chips: the first `limit`, then
 * "+N more", which opens the node's log; every one without a limit.
 */
export function NodeRunOutputs({ nodeId, result, limit }: { nodeId: string; result: NodeResult; limit?: number }) {
  const { t } = useTranslation();
  const openLogs = useSetAtom(nodeLogsTargetAtom);
  const [copied, copy] = useCopied();
  const entries = Object.entries(result.outputs ?? {});
  const shown = limit === undefined ? entries : entries.slice(0, limit);
  const hidden = entries.length - shown.length;
  const nodePaths = entries.filter(([, value]) => classifyOutput(value) === 'path').map(([, value]) => outputText(value));
  return (
    <>
      {shown.map(([name, value]) => (
        <OutputRow
          key={name} nodeId={nodeId} name={name} value={value} result={result} nodePaths={nodePaths}
          copied={copied === name} onCopy={copy}
        />
      ))}
      {hidden > 0 && (
        <button type="button" className="node-run-link node-run-more nodrag" onClick={() => openLogs(nodeId)}>
          {t('runFeedback.more', { count: hidden })}
        </button>
      )}
    </>
  );
}

function NodeRunResult({ nodeId }: { nodeId: string }) {
  const { t } = useTranslation();
  const result = useAtomValue(nodeResultAtomFamily(nodeId));
  const openLogs = useSetAtom(nodeLogsTargetAtom);
  const [copied, copy] = useCopied();
  if (!result) return null;

  const staleProps = result.stale
    ? { 'data-stale': 'true', title: t('runFeedback.fromLastRun') }
    : {};

  if (result.status === 'error') {
    const reason = result.error ?? '';
    return (
      <div className="node-run-result is-error nodrag" {...staleProps}>
        {reason && <p className="node-run-error" title={reason}>{firstLine(reason)}</p>}
        <div className="node-run-error-actions">
          <button type="button" className="node-run-link nodrag" onClick={() => openLogs(nodeId)}>{t('runFeedback.viewLog')}</button>
          {reason && (
            <button type="button" className="node-run-link nodrag" onClick={() => copy('error', reason)}>
              {copied === 'error' ? t('runFeedback.copied') : t('runFeedback.copy')}
            </button>
          )}
        </div>
      </div>
    );
  }

  if ((result.status !== 'completed' && result.status !== 'cached') || !result.outputs) return null;
  if (Object.keys(result.outputs).length === 0) return null;

  return (
    <div className="node-run-result nodrag" {...staleProps}>
      <NodeRunOutputs nodeId={nodeId} result={result} limit={VISIBLE_OUTPUTS} />
    </div>
  );
}

export default memo(NodeRunResult);
