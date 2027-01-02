// What the last run produced, shown on the node under its parameters: short
// values as "name  value" rows, files as chips, or the failure reason with a
// way to the node's log. Takes no space when there is nothing to show. The
// inspector's Run tab lists the same rows, all of them.

import { memo, useState } from 'react';
import { useAtomValue, useSetAtom } from 'jotai';
import { useTranslation } from 'react-i18next';
import { ResultListButton } from '../../components/canvas/NodeResultMenu';
import Icon from '../../components/ui/Icon';
import { paramLabel } from '../../utils/paramLabels';
import type { NodeOutputValue } from '../../types';
import { isHeadPage } from '../../utils/nodePreview';
import { useOpenResult } from './openResult';
import { chooseResult } from './resultChoice';
import { inOrder, resultKind } from './resultKind';
import type { StepResult } from './stepResults';
import {
  classifyOutput,
  fileName,
  firstLine,
  nodeLogsTargetAtom,
  nodeResultAtomFamily,
  outputText,
  previewForOutput,
  shortPaths,
  type NodeResult,
} from './runResults';
import '../../i18n/locales/en-surfaces/canvas';
import '../../i18n/locales/en-surfaces/runFeedback';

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

/** What was copied a moment ago, by its key, and the way to copy. */
export function useCopied(): [string | null, (key: string, text: string) => void] {
  const [copied, setCopied] = useState<string | null>(null);
  return [copied, (key, text) => {
    copyText(text);
    setCopied(key);
    window.setTimeout(() => setCopied(current => current === key ? null : current), 1200);
  }];
}

function OutputRow({ nodeId, name, value, result, nodePaths, onStep, copied, onCopy }: {
  nodeId: string;
  name: string;
  value: NodeOutputValue;
  result: NodeResult;
  /** Every file output of the node, to tell which one its preview shows. */
  nodePaths: readonly string[];
  /** The row stands on the step itself. */
  onStep: boolean;
  copied: boolean;
  onCopy: (key: string, text: string) => void;
}) {
  const { t, i18n } = useTranslation();
  const openResult = useOpenResult();
  const text = outputText(value);
  // Named as the node names its output port.
  const label = paramLabel(name);

  if (classifyOutput(value) === 'path') {
    const file = fileName(text);
    const preview = previewForOutput(text, result.previewPath, nodePaths);
    const open = () => {
      const opened = { runId: result.runId, nodeId, path: text, retry: result.previewRetry };
      if (!onStep) { openResult(opened, preview); return; }
      // A view made from the file is a result of its own on the step: a name there opens what it names.
      chooseResult(nodeId, { path: text, kind: resultKind(text), output: name });
      openResult(opened, preview && isHeadPage(preview) ? preview : null);
    };
    return (
      <div className="node-run-output is-path">
        <span className="node-run-output-name" title={label}>{label}</span>
        <button
          type="button"
          className="node-run-output-chip nodrag"
          title={t('runFeedback.openPreview', { path: text })}
          onClick={event => { if (event.detail < 2) open(); }}
        >
          {file}
        </button>
        <button
          type="button"
          className="node-run-output-copy nodrag"
          aria-label={t('runFeedback.copyPath', { path: text })}
          title={copied ? t('runFeedback.copied') : t('runFeedback.copyPath', { path: text })}
          onClick={() => onCopy(name, text)}
        >
          <Icon name={copied ? 'check' : 'copy'} size={11} />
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

type Output = [name: string, value: NodeOutputValue];
const isFile = ([, value]: Output) => classifyOutput(value) === 'path';

/** The files in the order in which the step shows them, as after a run in the cloud; each value stays where it is. */
function withFilesInOrder(entries: Output[]): Output[] {
  const files = inOrder(entries.filter(isFile).map(entry => ({ entry, kind: resultKind(outputText(entry[1])) })));
  return entries.map(entry => (isFile(entry) ? files.shift()!.entry : entry));
}

/**
 * The outputs of a finished node as rows and chips: the first `limit`, then
 * "+N more"; every one without a limit. `onStep`: they stand on the step, which
 * shows first what was opened there. "+N more" opens the list of its `files`,
 * or the node's log where one that is not shown is a value, which only the log has.
 */
export function NodeRunOutputs({ nodeId, result, limit, onStep = false, files }: {
  nodeId: string; result: NodeResult; limit?: number; onStep?: boolean; files?: StepResult[];
}) {
  const { t } = useTranslation();
  const openLogs = useSetAtom(nodeLogsTargetAtom);
  const [copied, copy] = useCopied();
  const given: Output[] = Object.entries(result.outputs ?? {});
  const entries = onStep ? withFilesInOrder(given) : given;
  const shown = limit === undefined ? entries : entries.slice(0, limit);
  const hidden = entries.length - shown.length;
  const nodePaths = entries.filter(isFile).map(([, value]) => outputText(value));
  return (
    <>
      {shown.map(([name, value]) => (
        <OutputRow
          key={name} nodeId={nodeId} name={name} value={value} result={result} nodePaths={nodePaths} onStep={onStep}
          copied={copied === name} onCopy={copy}
        />
      ))}
      {hidden > 0 && (files?.length && entries.slice(shown.length).every(isFile) ? (
        <ResultListButton results={files} label={t('canvas.allResults')} className="node-run-link node-run-more">
          {t('runFeedback.more', { count: hidden })}
        </ResultListButton>
      ) : (
        <button type="button" className="node-run-link node-run-more nodrag" onClick={() => openLogs(nodeId)}>
          {t('runFeedback.more', { count: hidden })}
        </button>
      ))}
    </>
  );
}

/** `namedFor`: the run whose only file is named right below, by the frame that shows it. `files`: what the eye lists. */
function NodeRunResult({ nodeId, namedFor, files }: { nodeId: string; namedFor?: string; files?: StepResult[] }) {
  const { t } = useTranslation();
  const result = useAtomValue(nodeResultAtomFamily(nodeId));
  const openLogs = useSetAtom(nodeLogsTargetAtom);
  const [copied, copy] = useCopied();
  if (!result) return null;

  const staleProps = result.stale
    ? { 'data-stale': 'true', title: t('runFeedback.staleTitle') }
    : {};

  if (result.status === 'error') {
    const reason = result.error ?? '';
    return (
      <div className="node-run-result is-error nodrag" {...staleProps}>
        {reason && <p className="node-run-error" title={reason}>{shortPaths(firstLine(reason))}</p>}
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
  const count = Object.keys(result.outputs).length;
  if (count === 0 || (count === 1 && result.runId === namedFor)) return null;

  return (
    <div className="node-run-result nodrag" {...staleProps}>
      <NodeRunOutputs nodeId={nodeId} result={result} limit={VISIBLE_OUTPUTS} onStep files={files} />
    </div>
  );
}

export default memo(NodeRunResult);
