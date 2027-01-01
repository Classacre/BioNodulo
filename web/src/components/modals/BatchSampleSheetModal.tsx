import { useEffect, useMemo, useRef, useState } from 'react';
import type { ChangeEvent } from 'react';
import { useAtomValue } from 'jotai';
import type { TFunction } from 'i18next';
import { useTranslation } from 'react-i18next';
import Icon from '../ui/Icon';
import { Skeleton } from '../ui/Skeleton';
import { useComputeTerms } from '../../features/cloudRuns/computeRates';
import { sheetBlockers, sheetSummary, type RefusedCell } from '../../features/issues/sheetGate';
import { fieldOf, isLinked, linkedInputs, paramKeys, typedErrorText, typedTogether, type BulkField } from '../../features/modals/bulkParams';
import { nodeMeta } from '../canvas/model/toGraphNode';
import { cloudConfigAtom, computeSpecAtom } from '../../state/appAtoms';
import type { ObjectInfo, Workflow, WorkflowNode, WorkflowParameter } from '../../types';
import { specCreditsPerHour, specLabel } from '../../utils/computeSpec';
import { gathersLinks } from '../../utils/inputLinks';
import { choiceText } from '../../utils/nodeLayout';
import { withParams } from '../../utils/ownFile';
import { isBlankValue } from '../../utils/paramValidation';
import { coerceWorkflowParameterInput } from '../../utils/workflowParameters';
import { logError } from '../../state/logging';
import Dialog from '../ui/Dialog';
import '../../i18n/locales/en-surfaces/cloudCharge';
import '../../i18n/locales/en-surfaces/batchSampleSheet';

export interface SampleSheetRun {
  rowIndex: number;
  name: string;
  workflow: Workflow;
  parameters?: Record<string, unknown>;
  /** The column that set a node's parameter, by "<node id>::<parameter>": what a refusal names. */
  columns?: Record<string, string>;
  /** The cells whose text is no value of what their column sets: the sheet is not sent while there is one. */
  refused?: RefusedCell[];
}

interface BatchSampleSheetModalProps {
  workflow: Workflow;
  /** The node catalogue, to check each row as it will run before anything is sent. */
  objectInfo?: ObjectInfo;
  onClose: () => void;
  /** Resolves to the ids of the runs started; none keeps the dialog and its sheet open. */
  onSubmit: (runs: SampleSheetRun[]) => Promise<readonly string[]>;
}

interface ParsedSheet {
  delimiter: ',' | '\t';
  headers: string[];
  rows: string[][];
}

const NO_CATALOGUE: ObjectInfo = {};
const MAX_PREVIEW_ROWS = 8;
const SKIP_VALUE = '__skip__';
const NAME_VALUE = '__name__';
const WORKFLOW_PARAMETER_PREFIX = '__workflow_parameter__::';

const INPUT_STYLE = {
  padding: '6px 10px',
  border: '1px solid var(--border)',
  borderRadius: 6,
  background: 'var(--surface-2)',
  color: 'var(--text)',
  fontSize: 12,
} as const;

function detectDelimiter(line: string): ',' | '\t' {
  const tabs = (line.match(/\t/g) ?? []).length;
  const commas = (line.match(/,/g) ?? []).length;
  return tabs > commas ? '\t' : ',';
}

/**
 * The cells of a sheet, row by row. Double quotes around a whole cell enclose
 * it: it can hold the delimiter, line breaks and, doubled, a quote. Any other
 * quote is part of the text.
 */
function cellsOf(text: string, delimiter: ParsedSheet['delimiter']): string[][] {
  const cell = new RegExp(` *"([^"]*(?:""[^"]*)*)" *(?=[${delimiter}\\n]|$)|[^${delimiter}\\n]*`, 'y');
  const rows: string[][] = [[]];
  for (let at = 0; at <= text.length; at += 1) {
    cell.lastIndex = at;
    const [whole, quoted] = cell.exec(text) ?? [''];
    rows[rows.length - 1].push((quoted?.replace(/""/g, '"') ?? whole).trim());
    at += whole.length;
    if (text[at] === '\n') rows.push([]);
  }
  return rows;
}

function parseSheet(text: string): ParsedSheet | null {
  const sheet = text.replace(/\r\n?/g, '\n');
  const delimiter = detectDelimiter(sheet.split('\n').find(line => line.trim()) ?? '');
  // An empty line is no row; one of commas only is.
  const [headers, ...rows] = cellsOf(sheet, delimiter).filter(row => row.some(Boolean) || (delimiter === ',' && row.length > 1));
  return headers ? { delimiter, headers, rows } : null;
}

/**
 * What a chosen mapping is kept under: the name of its column, so that it
 * stays with it when a corrected sheet has its columns in another order. A
 * name that is missing or stands there twice does not tell which column it is:
 * such a choice holds only while the first row stays as it is.
 */
function columnKeys(headers: readonly string[]): string[] {
  const names = headers.map(header => `:${header.toLowerCase()}`);
  return names.map((name, index) => (isOneOfAKind(headers, index) ? name : JSON.stringify([index, ...names])));
}

/** Whether the name of a column tells it from the others. */
function isOneOfAKind(headers: readonly string[], index: number): boolean {
  const name = headers[index].toLowerCase();
  return Boolean(name) && headers.every((header, other) => other === index || header.toLowerCase() !== name);
}

function nodeLabel(node: WorkflowNode): string {
  return node.ui?.title || node.node_info?.display_name || node.type;
}

function workflowParameterMapping(parameter: WorkflowParameter): string {
  return `${WORKFLOW_PARAMETER_PREFIX}${parameter.name}`;
}

function workflowParameterName(mapping: string): string | null {
  if (!mapping.startsWith(WORKFLOW_PARAMETER_PREFIX)) return null;
  return mapping.slice(WORKFLOW_PARAMETER_PREFIX.length);
}

/**
 * Whether an empty text is no answer for an input: the step needs it, nothing
 * stands in for it, and it is no choice from a list (a blank can be one). The
 * check for empty inputs passes a stored empty text, so an empty cell of such
 * an input is left unset, which names it.
 */
function needsText({ spec, optional }: BulkField): boolean {
  return spec !== undefined && !optional && spec.default === undefined && !spec.options?.length;
}

/**
 * One run for each row of the sheet. A cell is read as a value of the input its
 * column sets, by that input's declaration and together with the other cells
 * of the row (features/modals/bulkParams.ts), never by what the workflow holds
 * there. An empty cell unsets the parameter, as emptying its field does; of a
 * workflow parameter it is no override. A cell beyond the last column is
 * refused: a comma that is not in quotes has moved the values of the row.
 */
function runsOf(
  { headers, rows }: ParsedSheet, columnMap: Record<number, string>, workflow: Workflow, objectInfo: ObjectInfo, namePrefix: string, t: TFunction,
): SampleSheetRun[] {
  const sheetColumns = headers.map((header, index) => ({
    index, mapping: columnMap[index] ?? SKIP_VALUE, header: header || t('batchSampleSheet.columnFallback', { index: index + 1 }),
  }));
  const nameColumns = sheetColumns.filter(({ mapping }) => mapping === NAME_VALUE);
  const parameterColumns = sheetColumns.flatMap(column => {
    const parameter = workflow.parameters?.find(({ name }) => name === workflowParameterName(column.mapping));
    return parameter ? [{ ...column, parameter }] : [];
  });
  const fieldColumns = new Map(workflow.nodes.map(node => [node.id, sheetColumns.flatMap(column => {
    const [nodeId, key] = column.mapping.split('::');
    return key && nodeId === node.id ? [{ ...column, field: fieldOf(node, key, objectInfo) }] : [];
  })]));
  const columns = Object.fromEntries([...fieldColumns.values()].flat().map(({ mapping, header }) => [mapping, header]));

  return rows.map((row, rowIndex) => {
    const refused = new Map<number, RefusedCell>();
    const refuse = ({ index, header }: { index: number; header: string }, reason: string) => {
      refused.set(index, { column: header, text: row[index] ?? '', reason });
    };
    const name = nameColumns.map(({ index }) => row[index] ?? '').filter(Boolean).pop() ?? `${namePrefix} ${rowIndex + 1}`;
    const parameters: Record<string, unknown> = {};
    for (const column of parameterColumns) {
      try {
        const value = coerceWorkflowParameterInput(column.parameter, row[column.index] ?? '');
        if (value !== undefined) parameters[column.parameter.name] = value;
      } catch (err) {
        refuse(column, err instanceof Error ? err.message : String(err));
      }
    }
    row.slice(headers.length).forEach((text, place) => {
      const index = headers.length + place;
      if (text) refuse({ index, header: t('batchSampleSheet.columnFallback', { index: index + 1 }) }, t('batchSampleSheet.extraCell'));
    });
    const nodes = workflow.nodes.map(node => {
      const given = (fieldColumns.get(node.id) ?? []).map(column => ({ ...column, text: row[column.index] ?? '' }));
      if (given.length === 0) return node;
      const params: Record<string, unknown> = {};
      typedTogether(given).forEach((typed, position) => {
        const { field, text } = given[position];
        if (!('error' in typed)) params[field.key] = typed.value === '' && needsText(field) ? undefined : typed.value;
        else if (isBlankValue(text)) params[field.key] = undefined;
        else {
          // Kept as written, so the check for empty inputs does not name the cell a second time.
          params[field.key] = text;
          refuse(given[position], `${field.title}: ${typedErrorText(t, typed.error, field.spec)}`);
        }
      });
      return { ...node, params: withParams(nodeMeta(node, objectInfo), node.params, params) };
    });
    return {
      rowIndex,
      name,
      workflow: { ...workflow, nodes, name },
      parameters,
      columns,
      refused: [...refused].sort(([a], [b]) => a - b).map(([, cell]) => cell),
    };
  });
}

/** The machine every row runs on in the cloud, what it costs an hour and from when to when. A rate, not a total: nobody knows how long a run takes. */
function SheetMachine({ count }: { count: number }) {
  const { t } = useTranslation();
  const spec = useAtomValue(computeSpecAtom);
  const { rates } = useComputeTerms();
  const each = specCreditsPerHour(spec, rates);
  return (
    <p style={{ margin: 0, color: 'var(--text-muted)', fontSize: 12 }}>
      {t('batchSampleSheet.machine', {
        count, machine: specLabel(spec, rates), each: each.toLocaleString(), all: (each * count).toLocaleString(),
      })}{' '}
      {t(count === 1 ? 'cloudCharge.rule' : 'cloudCharge.ruleEach')}
    </p>
  );
}

export default function BatchSampleSheetModal({ workflow, objectInfo = NO_CATALOGUE, onClose, onSubmit }: BatchSampleSheetModalProps) {
  const { t } = useTranslation();
  const runsInCloud = Boolean(useAtomValue(cloudConfigAtom)?.editorMode);
  const [rawText, setRawText] = useState('');
  // What the person chose for a column, by columnKeys; the other columns are matched by name.
  const [chosenMap, setChosenMap] = useState<Readonly<Record<string, string>>>({});
  const [namePrefix, setNamePrefix] = useState(workflow.name || t('batchSampleSheet.defaultNamePrefix'));
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  // The reason stands below the mapping, which a sheet with many columns pushes out of sight.
  const errorRef = useRef<HTMLDivElement>(null);
  useEffect(() => { if (error) errorRef.current?.scrollIntoView?.({ block: 'nearest' }); }, [error]);

  const parsed = useMemo(() => parseSheet(rawText), [rawText]);
  // What a column can set. A run takes an input that a link feeds from the link, so a column cannot set it.
  const settable = useMemo(() => {
    const linked = linkedInputs({ edges: workflow.edges });
    return workflow.nodes.map(node => ({ node, keys: [...paramKeys(node, objectInfo)].filter(key => !isLinked(linked, node, key)) }));
  }, [workflow.nodes, workflow.edges, objectInfo]);

  // An emptied sheet starts over.
  const empty = parsed === null;
  useEffect(() => { if (empty) setChosenMap({}); }, [empty]);

  const keys = useMemo(() => columnKeys(parsed?.headers ?? []), [parsed]);
  const columnMap = useMemo(() => {
    const next: Record<number, string> = {};
    let nameAssigned = keys.some(key => chosenMap[key] === NAME_VALUE);
    keys.forEach((columnKey, index) => {
      if (chosenMap[columnKey]) {
        next[index] = chosenMap[columnKey];
        return;
      }
      const lower = parsed!.headers[index].toLowerCase();
      const workflowParameter = workflow.parameters?.find(parameter => parameter.name.toLowerCase() === lower);
      if (workflowParameter) {
        next[index] = workflowParameterMapping(workflowParameter);
        return;
      }
      if (!nameAssigned && (lower === 'sample' || lower === 'name' || lower === 'sample_id' || lower === 'id')) {
        next[index] = NAME_VALUE;
        nameAssigned = true;
        return;
      }
      const named = settable.flatMap(({ node, keys: own }) => own.filter(key => key.toLowerCase() === lower).map(key => ({ node, key })));
      // A step that stores the parameter goes before one that only could.
      const guess = named.find(({ node, key }) => key in (node.params ?? {})) ?? named[0];
      next[index] = guess ? `${guess.node.id}::${guess.key}` : SKIP_VALUE;
    });
    return next;
  }, [parsed, keys, chosenMap, settable, workflow.parameters]);

  const paramOptions = useMemo(() => {
    const options: { value: string; label: string; group: string }[] = [];
    for (const parameter of workflow.parameters ?? []) {
      options.push({
        value: workflowParameterMapping(parameter),
        label: t('batchSampleSheet.workflowParamOptionLabel', { param: parameter.name }),
        group: 'workflow',
      });
    }
    for (const { node, keys } of settable) {
      const label = nodeLabel(node);
      for (const param of keys) {
        options.push({
          value: `${node.id}::${param}`,
          label: t('batchSampleSheet.paramOptionLabel', { node: label, param }),
          group: node.type,
        });
      }
    }
    return options;
  }, [t, settable, workflow.parameters]);

  /** What a person cannot know about the cells of a column: how to give several values, and what the step calls its choices. */
  const columnHints = (mapping: string | undefined): string[] => {
    const [nodeId, key] = (mapping ?? '').split('::');
    const node = key ? workflow.nodes.find(({ id }) => id === nodeId) : undefined;
    const spec = node && fieldOf(node, key, objectInfo).spec;
    return [
      ...(gathersLinks(spec) ? [t('batchSampleSheet.severalValues')] : []),
      ...(spec?.option_labels && spec.options
        ? [t('batchSampleSheet.choices', { options: spec.options.map(option => choiceText(spec, option)).join(', ') })] : []),
    ];
  };

  const columnName = (index: number) => {
    const headers = parsed?.headers ?? [];
    const place = isOneOfAKind(headers, index) ? '' : t('batchSampleSheet.columnFallback', { index: index + 1 });
    return `"${[headers[index], place].filter(Boolean).join(' ')}"`;
  };
  // Columns that set one thing between them: only the last would count, so the sheet is not sent.
  const clashes = useMemo(() => {
    const byTarget = new Map<string, number[]>();
    for (const [index, target] of Object.entries(columnMap)) {
      if (target !== SKIP_VALUE) byTarget.set(target, [...(byTarget.get(target) ?? []), Number(index)]);
    }
    return [...byTarget].filter(([, columns]) => columns.length > 1);
  }, [columnMap]);
  const clashText = (target: string, columns: readonly number[]) => t('batchSampleSheet.errors.sameTarget', {
    columns: columns.map(columnName).join(', '),
    target: target === NAME_VALUE ? t('batchSampleSheet.runName') : paramOptions.find(({ value }) => value === target)?.label ?? target,
  });

  const handleFile = (event: ChangeEvent<HTMLInputElement>) => {
    const file = event.target.files?.[0];
    // The browser reports no change when the same file is chosen again, as after a correction.
    event.target.value = '';
    if (!file) return;
    const reader = new FileReader();
    reader.onload = () => {
      setRawText(String(reader.result || ''));
    };
    reader.readAsText(file);
  };

  // The runs as they are sent: the preview shows the first of these same runs.
  const runs = useMemo(() => (
    parsed ? runsOf(parsed, columnMap, workflow, objectInfo, namePrefix, t) : []
  ), [parsed, columnMap, workflow, objectInfo, namePrefix, t]);
  const previewRuns = runs.slice(0, MAX_PREVIEW_ROWS);
  const mappedColumnCount = useMemo(() => (
    Object.values(columnMap).filter(value => value !== SKIP_VALUE).length
  ), [columnMap]);

  const handleSubmit = async () => {
    if (!parsed) {
      setError(t('batchSampleSheet.errors.emptySheet'));
      return;
    }
    if (parsed.rows.length === 0) {
      setError(t('batchSampleSheet.errors.noRows'));
      return;
    }
    if (mappedColumnCount === 0) {
      setError(t('batchSampleSheet.errors.noMapping'));
      return;
    }
    if (clashes.length > 0) {
      setError(clashes.map(([target, columns]) => clashText(target, columns)).join('\n'));
      return;
    }
    // A cell that is wrong or left empty is named here, where the sheet can be fixed.
    const rows = sheetBlockers(runs, workflow, objectInfo).rows;
    if (rows.length > 0) {
      setError(sheetSummary(rows));
      return;
    }
    setError(null);
    setSubmitting(true);
    try {
      const started = await onSubmit(runs);
      if (started.length > 0) onClose();
      else setError(t('batchSampleSheet.errors.notStarted'));
    } catch (err) {
      logError('batchSampleSheet.submit', err);
      setError(t('console.actions.sampleSheetBatchFailed'));
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <Dialog
      title={t('batchSampleSheet.title')}
      onClose={onClose}
      width={760}
      maxHeight="85vh"
      footer={(
        <>
          <button className="btn btn-sm" onClick={onClose}>{t('common.cancel')}</button>
          <button
            className="btn btn-primary btn-sm"
            disabled={!parsed || parsed.rows.length === 0 || mappedColumnCount === 0 || submitting}
            onClick={handleSubmit}
          >
            <Icon name="play" size={12} />
            {submitting
              ? ` ${t('batchSampleSheet.submitting')}`
              : ` ${t('batchSampleSheet.queueRuns', { count: parsed?.rows.length ?? 0 })}`}
          </button>
        </>
      )}
    >
      <div style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
        <p style={{ margin: 0, color: 'var(--text-muted)', fontSize: 12 }}>
          {t('batchSampleSheet.description')}
        </p>
        <div style={{ display: 'flex', gap: 8, alignItems: 'center' }}>
          <label className="btn btn-sm" style={{ cursor: 'pointer' }}>
            <Icon name="import" size={12} /> {t('batchSampleSheet.upload')}
            <input
              type="file"
              accept=".csv,.tsv,.txt"
              style={{ display: 'none' }}
              onChange={handleFile}
            />
          </label>
          <input
            placeholder={t('batchSampleSheet.runNamePrefixPlaceholder')}
            value={namePrefix}
            onChange={event => setNamePrefix(event.target.value)}
            style={{ ...INPUT_STYLE, flex: 1, maxWidth: 240 }}
          />
          {parsed && (
            <span style={{ color: 'var(--text-muted)', fontSize: 12 }}>
              {t('batchSampleSheet.sheetSummary', {
                rows: t('batchSampleSheet.rowCount', { count: parsed.rows.length }),
                columns: t('batchSampleSheet.columnCount', { count: parsed.headers.length }),
                format: parsed.delimiter === '\t' ? 'TSV' : 'CSV',
              })}
            </span>
          )}
        </div>
        <textarea
          placeholder={t('batchSampleSheet.sheetPlaceholder')}
          value={rawText}
          onChange={event => setRawText(event.target.value)}
          style={{ ...INPUT_STYLE, minHeight: 120, fontFamily: 'JetBrains Mono, ui-monospace, monospace', resize: 'vertical' }}
        />
        {!parsed && rawText.length === 0 && (
          <div style={{ display: 'flex', flexDirection: 'column', gap: 6, padding: '8px 12px' }}>
            <Skeleton variant="text" width="40%" height={12} />
            <Skeleton variant="text" width="80%" height={12} />
            <Skeleton variant="text" width="60%" height={12} />
          </div>
        )}
        {parsed && (
          <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
            <strong style={{ fontSize: 12, color: 'var(--text-muted)' }}>{t('batchSampleSheet.columnMapping')}</strong>
            <p style={{ margin: 0, color: 'var(--muted)', fontSize: 12 }}>
              {t('batchSampleSheet.emptyCells')}
              {(workflow.parameters?.length ?? 0) > 0 && ` ${t('batchSampleSheet.emptyWorkflowCells')}`}
            </p>
            <div style={{ display: 'grid', gridTemplateColumns: 'repeat(2, minmax(0, 1fr))', gap: 6 }}>
              {parsed.headers.map((header, index) => (
                <div key={`${header}-${index}`} style={{ display: 'flex', flexDirection: 'column', gap: 4 }}>
                  <span style={{ fontSize: 11, color: 'var(--text-muted)', overflowWrap: 'anywhere' }}>{header || t('batchSampleSheet.columnFallback', { index: index + 1 })}</span>
                  <select
                    value={columnMap[index] ?? SKIP_VALUE}
                    onChange={event => setChosenMap(prev => ({ ...prev, [keys[index]]: event.target.value }))}
                    style={INPUT_STYLE}
                  >
                    <option value={SKIP_VALUE}>{t('batchSampleSheet.skip')}</option>
                    <option value={NAME_VALUE}>{t('batchSampleSheet.useAsRunName')}</option>
                    {paramOptions.map(option => (
                      <option key={option.value} value={option.value}>{option.label}</option>
                    ))}
                  </select>
                  {clashes.filter(([, columns]) => columns.includes(index)).map(([target, columns]) => (
                    <span key={target} style={{ fontSize: 11, color: 'var(--danger, #dc3545)', overflowWrap: 'anywhere' }}>{clashText(target, columns)}</span>
                  ))}
                  {columnHints(columnMap[index]).map(hint => (
                    <span key={hint} style={{ fontSize: 11, color: 'var(--muted)', overflowWrap: 'anywhere' }}>{hint}</span>
                  ))}
                </div>
              ))}
            </div>
          </div>
        )}
        {parsed && previewRuns.length > 0 && (
          <div style={{ display: 'flex', flexDirection: 'column', gap: 4 }}>
            <strong style={{ fontSize: 12, color: 'var(--text-muted)' }}>
              {t('batchSampleSheet.preview', {
                shown: Math.min(previewRuns.length, MAX_PREVIEW_ROWS),
                total: parsed.rows.length,
              })}
            </strong>
            <ol style={{ margin: 0, paddingLeft: 18, fontSize: 12, color: 'var(--text)' }}>
              {previewRuns.map(run => (
                <li key={run.rowIndex}>{run.name}</li>
              ))}
            </ol>
          </div>
        )}
        {runsInCloud && parsed && parsed.rows.length > 0 && <SheetMachine count={parsed.rows.length} />}
        {error && <div ref={errorRef} role="alert" style={{ color: 'var(--danger, #dc3545)', fontSize: 12, whiteSpace: 'pre-line' }}>{error}</div>}
      </div>
    </Dialog>
  );
}
