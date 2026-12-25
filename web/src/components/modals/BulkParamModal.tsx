// Bulk parameter editor.
//
// When the user has multiple nodes selected, this modal surfaces every
// parameter that exists on *every* selected node (intersection, not union:
// applying a value to a node that doesn't expose the key would silently no-op
// or, worse, introduce a stray field), shows the current values (with
// "[varies]" when they disagree), and lets a single edit fan out across the
// whole selection.
//
// We deliberately omit the per-spec widget rendering and use a plain text
// input: the node body already handles type-aware UI when editing one node at
// a time, and the bulk path is for quick "set --threads 8 across these 6
// aligners" jobs where a text input is good enough. What the text means is the
// declared input's business on each node (features/modals/bulkParams.ts). A
// field typed in and emptied again unsets the parameter, as emptying it on the
// node does, and says so; a text that is no value for one of the nodes gets
// its reason under the field, and nothing is applied until it is right. A
// parameter that a link feeds on some of the nodes is not changed there, and
// says so; one that a link feeds on all of them is not offered.

import { useId, useMemo, useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';
import type { TFunction } from 'i18next';
import { Dialog } from '../ui/Dialog';
import {
  sharedParams, typedErrorText, typedTogether, type BulkParam, type TypedValue,
} from '../../features/modals/bulkParams';
import type { BulkParamChange } from '../../features/modals/useBulkParamApply';
import type { ObjectInfo, WorkflowNode } from '../../types';
import '../../i18n/locales/en-surfaces/paramBulk';

interface BulkParamModalProps {
  nodes: WorkflowNode[];                            // the selected nodes
  objectInfo: ObjectInfo;
  /** The inputs of the open level that a link feeds (linkedInputs). */
  linked?: ReadonlySet<string>;
  onApply: (changes: BulkParamChange[]) => void;
  onClose: () => void;
}

const NONE_LINKED: ReadonlySet<string> = new Set();

function describeValue(value: unknown): string {
  if (value === undefined || value === null || value === '') return '';
  if (typeof value === 'object') return JSON.stringify(value);
  return String(value);
}

/** What the field shows before anything is typed: the value the nodes have in common, or that they differ. */
function placeholderOf({ fields }: BulkParam, t: TFunction): string {
  const shown = fields.map(field => describeValue(field.current));
  if (shown.some(text => text !== shown[0])) return t('paramBulk.variesPlaceholder');
  const unset = fields.every(field => field.optional && (field.current === undefined || field.current === null));
  return unset ? t('canvas.field.useToolDefault') : shown[0];
}

type Results = ReadonlyMap<string, TypedValue>;

/** What the text typed for each changed parameter is on each node, by parameter and node id: read with the node's other changes. */
function readDrafts(nodes: readonly WorkflowNode[], edited: readonly BulkParam[], drafts: Readonly<Record<string, string>>): Map<string, Results> {
  const read = new Map(edited.map(({ key }) => [key, new Map<string, TypedValue>()]));
  for (const { id } of nodes) {
    const given = edited.flatMap(({ key, fields }) => fields.filter(field => field.nodeId === id).map(field => ({ field, text: drafts[key] })));
    typedTogether(given).forEach((typed, index) => read.get(given[index].field.key)?.set(id, typed));
  }
  return read;
}

/** Why the text is no value for the selection, or null when every node takes it. It names the node when others take it. */
function reasonAgainst({ fields }: BulkParam, read: Results, t: TFunction): string | null {
  const reasons = fields.map(field => {
    const typed = read.get(field.nodeId);
    return typed && 'error' in typed ? typedErrorText(t, typed.error, field.spec) : null;
  });
  const first = reasons.findIndex(reason => reason !== null);
  if (first < 0) return null;
  return reasons.every(reason => reason === reasons[first]) ? reasons[first] : `${fields[first].title}: ${reasons[first]}`;
}

export default function BulkParamModal({ nodes, objectInfo, linked = NONE_LINKED, onApply, onClose }: BulkParamModalProps) {
  const { t } = useTranslation();
  const id = useId();
  const shared = useMemo(() => sharedParams(nodes, objectInfo, linked), [nodes, objectInfo, linked]);
  const listRef = useRef<HTMLDivElement>(null);

  // The parameters to change, with the text typed for each.
  const [drafts, setDrafts] = useState<Readonly<Record<string, string>>>({});
  // The fields left after an edit: from then on a reason shows, and follows the text.
  const [settled, setSettled] = useState<ReadonlySet<string>>(new Set());
  const isTouched = (key: string) => Object.prototype.hasOwnProperty.call(drafts, key);
  const edited = shared.filter(param => isTouched(param.key));
  const read = readDrafts(nodes, edited, drafts);
  const reasons = new Map(edited.map(param => [param.key, reasonAgainst(param, read.get(param.key) ?? new Map(), t)]));

  const settle = (keys: readonly string[]) => setSettled(prev => (
    keys.every(key => prev.has(key)) ? prev : new Set([...prev, ...keys])));

  const reset = (key: string) => {
    setDrafts(prev => Object.fromEntries(Object.entries(prev).filter(([other]) => other !== key)));
    setSettled(prev => new Set([...prev].filter(other => other !== key)));
  };

  const apply = () => {
    const wrong = edited.find(param => reasons.get(param.key));
    if (wrong) {
      settle(edited.map(param => param.key));
      Array.from(listRef.current?.querySelectorAll('input') ?? []).find(input => input.name === wrong.key)?.focus();
      return;
    }
    onApply(edited.map(({ key }) => ({
      key,
      values: new Map([...read.get(key) ?? []].flatMap(([nodeId, typed]) => ('error' in typed ? [] : [[nodeId, typed.value] as const]))),
    })));
    onClose();
  };

  const footer = (
    <>
      <button className="btn" type="button" onClick={onClose}>{t('common.cancel')}</button>
      <button className="btn btn-primary" type="button" onClick={apply} disabled={edited.length === 0}>
        {t('paramBulk.applyToNodes', { count: nodes.length })}
      </button>
    </>
  );

  return (
    <Dialog
      title={t('paramBulk.title')}
      width={620}
      onClose={onClose}
      footer={footer}
      header={
        <span>
          {t('paramBulk.headerLead')} <strong>{nodes.length}</strong> {t('paramBulk.selectedNode', { count: nodes.length })}.
          {shared.length === 0 && <span> {t('paramBulk.noCommonInline')}</span>}
        </span>
      }
    >
      {shared.length === 0 ? (
        <div style={{ color: 'var(--muted)', fontSize: 12, padding: '12px 0' }}>
          {t('paramBulk.noCommonBody')}
        </div>
      ) : (
        <div ref={listRef} style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
          {shared.map((param, index) => {
            const { key } = param;
            const touched = isTouched(key);
            const reason = settled.has(key) ? reasons.get(key) ?? null : null;
            const reasonId = `${id}-${index}`;
            return (
              <div
                key={key}
                style={{ display: 'grid', gridTemplateColumns: 'minmax(0, 2fr) minmax(0, 3fr) 30px', alignItems: 'center', columnGap: 8, rowGap: 4 }}
              >
                <label htmlFor={`${reasonId}-field`} style={{ minWidth: 0 }}>
                  <code style={{ fontSize: 12, color: 'var(--text)', overflowWrap: 'anywhere' }}>{key}</code>
                </label>
                <input
                  id={`${reasonId}-field`}
                  name={key}
                  type="text"
                  autoComplete="off"
                  spellCheck={false}
                  className="text-input"
                  value={drafts[key] ?? ''}
                  placeholder={touched ? t('paramBulk.clearedPlaceholder') : placeholderOf(param, t)}
                  aria-invalid={reason ? true : undefined}
                  aria-describedby={reason ? reasonId : undefined}
                  onChange={e => { const text = e.target.value; setDrafts(prev => ({ ...prev, [key]: text })); }}
                  // On the way to a button the row must not grow under the pointer; Apply shows the reasons itself.
                  onBlur={e => { if (touched && !(e.relatedTarget instanceof HTMLButtonElement)) settle([key]); }}
                  style={{ width: '100%', minWidth: 0, boxSizing: 'border-box', ...(reason ? { borderColor: 'var(--danger)' } : {}) }}
                />
                {touched ? (
                  <button
                    type="button"
                    className="btn btn-icon btn-sm"
                    onClick={() => reset(key)}
                    title={t('paramBulk.resetFieldTitle')}
                  >×</button>
                ) : <span />}
                {reason && <span id={reasonId} role="alert" className="bio-field-error" style={{ gridColumn: '2 / 3' }}>{reason}</span>}
                {param.linked.length > 0 && (
                  <span style={{ gridColumn: '2 / 3', fontSize: 11, color: 'var(--text-muted)', overflowWrap: 'anywhere' }}>
                    {t('paramBulk.linkedOn', { nodes: param.linked.join(', ') })}
                  </span>
                )}
              </div>
            );
          })}
        </div>
      )}
    </Dialog>
  );
}
