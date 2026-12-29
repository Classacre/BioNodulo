// The inspector's Parameters tab: every parameter of one node in the sections
// Required, Optional and Advanced, each row with the parameter's whole label,
// its raw option name, its control, its default and range and its
// description. A search box filters by label, raw name and description. A
// row says when its value differs from the default (with Reset), when a link
// sets it (no field then: the run uses the link), when another parameter's
// value brought it up, and, for a parameter the node does not use with the
// values set now, which values would. "Show on node" keeps an optional
// parameter on the node whatever its value. The fields are the node body's
// own (ParamControl), so they are checked and committed as on the node, and
// each edit is one undo step.
import { memo, useId, useMemo, useRef, useState, type Ref } from 'react';
import { useAtom } from 'jotai';
import { useTranslation } from 'react-i18next';
import type { TFunction } from 'i18next';
import ParamControl from '../../components/canvas/ParamControl';
import Icon from '../../components/ui/Icon';
import type { InputSpec, NodeMetadata } from '../../types';
import { gathersLinks } from '../../utils/inputLinks';
import { takesFreeText } from '../../utils/nodeInputVisibility';
import { choiceText, isInlineFileValueSpec, isInteractiveWidgetSpec } from '../../utils/nodeLayout';
import { paramLabel } from '../../utils/paramLabels';
import { isBlankValue } from '../../utils/paramValidation';
import { isParamChanged, partitionParams, switchedOnBy } from '../../utils/paramVisibility';
import { inspectorSectionsAtom, type ParamSection } from './inspectorState';
import '../../i18n/locales/en-surfaces/inspector';

const SECTIONS: readonly ParamSection[] = ['required', 'optional', 'advanced'];

/** Where a link that sets a parameter comes from. */
export interface ParamLink {
  /** The title of the node it comes from; of several links into one input, the last. */
  node: string;
  output: string;
  /** How many links go into the input. */
  count: number;
}

export interface InspectorParamsProps {
  meta: NodeMetadata | null;
  params: Record<string, unknown>;
  /** The parameters a link sets, by key. */
  links: ReadonlyMap<string, ParamLink>;
  /** The parameters kept on the node whatever their value (ui.shownParams). */
  kept: readonly string[];
  onParam(key: string, value: unknown): void;
  onShowOnNode(key: string, shown: boolean): void;
  searchRef?: Ref<HTMLInputElement>;
}

interface Row {
  key: string;
  spec: InputSpec;
  section: ParamSection;
  label: string;
  description: string;
  /** The node uses it with the values set now. */
  used: boolean;
}

function shown(value: unknown, spec: InputSpec): string | undefined {
  if (value === undefined || value === null || value === '') return undefined;
  return typeof value === 'object' ? JSON.stringify(value) : choiceText(spec, value);
}

function specOf(meta: NodeMetadata | null, key: string): InputSpec | undefined {
  return meta?.input_types?.required?.[key] ?? meta?.input_types?.optional?.[key];
}

/** Every parameter a field edits, in the catalogue's order, required ones first. */
export function inspectorRows(meta: NodeMetadata | null, params: Record<string, unknown>, linked: readonly string[]): Row[] {
  const required = meta?.input_types?.required ?? {};
  const entries = new Map<string, InputSpec>([...Object.entries(required), ...Object.entries(meta?.input_types?.optional ?? {})]);
  // The parameters the node draws, by the node body's own rule.
  const used = new Set(partitionParams(meta, params, linked, 'all').shown.map(entry => entry.key));
  const rows: Row[] = [];
  for (const [key, spec] of entries) {
    if (!isInteractiveWidgetSpec(spec) && !isInlineFileValueSpec(meta, key, spec)) continue;
    const isRequired = Object.prototype.hasOwnProperty.call(required, key);
    rows.push({
      key,
      spec,
      section: isRequired ? 'required' : spec.advanced ? 'advanced' : 'optional',
      label: paramLabel(key, spec),
      description: (spec.description || spec.tooltip || '').trim(),
      used: used.has(key),
    });
  }
  return rows;
}

/** Whether a row answers a search: every word of it is in the label, the raw name or the description. */
export function rowMatches(row: Pick<Row, 'key' | 'label' | 'description'>, query: string): boolean {
  const words = query.toLowerCase().split(/\s+/).filter(Boolean);
  if (words.length === 0) return true;
  const text = `${row.label} ${row.key} ${row.key.replace(/[_-]+/g, ' ')} ${row.description}`.toLowerCase();
  return words.every(word => text.includes(word));
}

/** The values of the other parameters a parameter is used with, in words. */
function usedWhen(spec: InputSpec, meta: NodeMetadata | null, t: TFunction): string {
  return Object.entries(spec.displayOptions?.show ?? {})
    .map(([controller, expected]) => t('inspector.params.condition', {
      param: paramLabel(controller, specOf(meta, controller)),
      values: (Array.isArray(expected) ? expected : [expected]).map(value => choiceText(specOf(meta, controller), value)).join(' / '),
    }))
    .join('; ');
}

interface ParamRowProps {
  row: Row;
  meta: NodeMetadata | null;
  params: Record<string, unknown>;
  link: ParamLink | undefined;
  kept: boolean;
  onParam(key: string, value: unknown): void;
  onShowOnNode(key: string, shown: boolean): void;
}

function ParamRow({ row, meta, params, link, kept, onParam, onShowOnNode }: ParamRowProps) {
  const { t } = useTranslation();
  const { key, spec, section, label, description } = row;
  const changed = isParamChanged(params, key, spec);
  // A required parameter without a default has nothing to go back to.
  const canReset = changed && !link && row.used && (section !== 'required' || !isBlankValue(spec.default));
  const switchedBy = row.used ? switchedOnBy(key, spec, meta, params) : [];
  // Beside a hidden field its default would say what the field holds.
  const fallback = spec.password ? undefined : shown(spec.default, spec);
  const range = spec.min !== undefined && spec.max !== undefined ? t('canvas.tooltip.range', { min: spec.min, max: spec.max })
    : spec.min !== undefined ? t('canvas.tooltip.atLeast', { min: spec.min })
      : spec.max !== undefined ? t('canvas.tooltip.atMost', { max: spec.max })
        : undefined;
  const facts = [fallback !== undefined ? t('canvas.tooltip.defaultValue', { value: fallback }) : undefined, range].filter(Boolean);

  let control;
  if (!row.used) {
    control = (
      <>
        <span className="inspector-param-label">{label}</span>
        <span className="inspector-param-unused">{t('inspector.params.usedWhen', { conditions: usedWhen(spec, meta, t) })}</span>
      </>
    );
  } else if (link) {
    control = (
      <>
        <span className="inspector-param-label">{label}</span>
        <span className="inspector-param-linked">
          <Icon name="link" size={12} />
          {link.count > 1 && gathersLinks(spec) ? t('inspector.params.severalLinks', { count: link.count })
            : t('canvas.tooltip.linkedFrom', { node: link.node, output: link.output })}
        </span>
      </>
    );
  } else {
    control = (
      <ParamControl
        variant="inspector"
        pKey={key}
        spec={spec}
        value={params[key]}
        optional={section !== 'required'}
        freeText={takesFreeText(spec, meta, params)}
        onCommit={value => onParam(key, value)}
      />
    );
  }

  return (
    <div
      className="inspector-param"
      data-param={key}
      data-changed={changed || undefined}
      data-linked={link ? true : undefined}
      data-unused={row.used ? undefined : true}
    >
      {control}
      <span className="inspector-param-key">
        <code>{key}</code>
        {changed && <span className="inspector-param-changed">{t('inspector.params.changed')}</span>}
      </span>
      <span className="inspector-param-actions">
        {canReset && (
          <button
            type="button"
            className="inspector-param-reset"
            title={fallback !== undefined ? t('inspector.params.resetTo', { value: fallback }) : t('inspector.params.resetTitle')}
            aria-label={t('inspector.params.resetLabel', { name: label })}
            onClick={() => onParam(key, undefined)}
          >
            {t('inspector.params.reset')}
          </button>
        )}
        {section !== 'required' && (
          <button
            type="button"
            className="inspector-param-keep"
            aria-pressed={kept}
            aria-label={t('inspector.params.showOnNodeLabel', { name: label })}
            title={t(kept ? 'inspector.params.shownOnNode' : 'inspector.params.showOnNode')}
            onClick={() => onShowOnNode(key, !kept)}
          >
            <Icon name="eye" size={13} />
          </button>
        )}
      </span>
      {(description || facts.length > 0 || switchedBy.length > 0) && (
        <span className="inspector-param-about">
          {description && <span className="inspector-param-desc">{description}</span>}
          {facts.length > 0 && <span className="inspector-param-facts">{facts.join(' · ')}</span>}
          {switchedBy.length > 0 && (
            <span className="inspector-param-facts">
              {t('inspector.params.switchedOn', { params: switchedBy.map(other => paramLabel(other, specOf(meta, other))).join(', ') })}
            </span>
          )}
        </span>
      )}
    </div>
  );
}

const SECTION_TITLES: Record<ParamSection, string> = {
  required: 'inspector.params.required',
  optional: 'inspector.params.optional',
  advanced: 'inspector.params.advanced',
};

// Rows beyond this many in one section are laid out only when scrolled to.
const LONG_SECTION = 60;

function InspectorParams({ meta, params, links, kept, onParam, onShowOnNode, searchRef }: InspectorParamsProps) {
  const { t } = useTranslation();
  const id = useId();
  const [query, setQuery] = useState('');
  const scrollRef = useRef<HTMLDivElement>(null);
  const [open, setOpen] = useAtom(inspectorSectionsAtom);
  const linked = useMemo(() => [...links.keys()], [links]);
  const rows = useMemo(() => inspectorRows(meta, params, linked), [meta, params, linked]);
  const searching = query.trim() !== '';
  const matching = searching ? rows.filter(row => rowMatches(row, query)) : rows;

  if (rows.length === 0) return <div className="inspector-scroll"><p className="inspector-empty">{t('inspector.params.none')}</p></div>;

  return (
    <div className="inspector-params">
      <div className="inspector-search">
        <Icon name="search" size={13} />
        <input
          ref={searchRef}
          type="search"
          data-inspector-focus=""
          placeholder={t('inspector.params.searchPlaceholder')}
          aria-label={t('inspector.params.searchLabel')}
          value={query}
          onChange={event => {
            setQuery(event.target.value);
            // The matches start at the top of the list, not under a section's head where the scroll had been.
            if (scrollRef.current) scrollRef.current.scrollTop = 0;
          }}
          onKeyDown={event => {
            // A search is cleared first; Escape on an empty box closes the panel.
            if (event.key === 'Escape' && query) {
              event.preventDefault();
              setQuery('');
            }
          }}
        />
      </div>
      <div ref={scrollRef} className="inspector-scroll" role="region" aria-label={t('inspector.params.listLabel')} tabIndex={-1}>
        {searching && matching.length === 0 && (
          <p className="inspector-empty" role="status">{t('inspector.params.noMatch', { query: query.trim() })}</p>
        )}
        {SECTIONS.map(section => {
          const sectionRows = matching.filter(row => row.section === section);
          if (sectionRows.length === 0) return null;
          const expanded = searching || open[section];
          const listId = `${id}-${section}`;
          return (
            <section key={section} className="inspector-section" data-section={section}>
              <h3 className="inspector-section-head">
                <button
                  type="button"
                  aria-expanded={expanded}
                  aria-controls={expanded ? listId : undefined}
                  disabled={searching}
                  onClick={() => setOpen(current => ({ ...current, [section]: !current[section] }))}
                >
                  <Icon name={expanded ? 'chevronDown' : 'chevronRight'} size={12} />
                  <span>{t(SECTION_TITLES[section])}</span>
                  <span className="inspector-section-count">{sectionRows.length}</span>
                </button>
              </h3>
              {expanded && (
                <div id={listId} className={`inspector-section-rows${sectionRows.length > LONG_SECTION ? ' is-long' : ''}`}>
                  {sectionRows.map(row => (
                    <ParamRow
                      key={row.key}
                      row={row}
                      meta={meta}
                      params={params}
                      link={links.get(row.key)}
                      kept={kept.includes(row.key)}
                      onParam={onParam}
                      onShowOnNode={onShowOnNode}
                    />
                  ))}
                </div>
              )}
            </section>
          );
        })}
      </div>
    </div>
  );
}

export default memo(InspectorParams);
