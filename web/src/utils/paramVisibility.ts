// Which parameters a node shows on its body. Most of the catalogue's
// parameters are optional and many are marked advanced, so by default a node
// shows what it cannot run without and what the user has set: its required
// parameters, the ones whose value differs from the default, the ones a link
// feeds, the ones the user chose to keep on the node and the ones a changed
// parameter switches on. The rest is one click
// away under "N more", the advanced ones a further click under "Advanced". A
// node with only a few parameters shows them all, and the setting "Parameters
// on nodes: All" shows everything everywhere.
import type { InputSpec, NodeMetadata } from '../types';
import { isNodeInputVisible } from './nodeInputVisibility';
import { getInteractiveWidgetEntries, type WidgetEntry } from './nodeLayout';

export type ParamDensity = 'compact' | 'all';
/** How far a node's hidden parameters are opened: the "more" ones, or those and the advanced ones. */
export type ParamsExpanded = 'more' | 'all';

/** A node with at most this many parameter fields shows every one of them. */
export const ALWAYS_SHOWN_PARAMS = 6;

export interface ParamLayers {
  shown: WidgetEntry[];
  more: WidgetEntry[];
  advanced: WidgetEntry[];
}

/** An unset value, or one meaning "use the tool's default" (an empty three-way choice). */
function unset(value: unknown): boolean {
  return value === undefined || value === null;
}

function sameValue(stored: unknown, fallback: unknown): boolean {
  if (Object.is(stored, fallback)) return true;
  if (unset(stored) || unset(fallback)) return false;
  if (typeof stored === 'object' || typeof fallback === 'object') return JSON.stringify(stored) === JSON.stringify(fallback);
  // A number kept as text ("4") is the same setting as the number.
  return String(stored) === String(fallback);
}

/** The user set this parameter: it is stored with a value other than its default. */
export function isParamChanged(params: Record<string, unknown>, key: string, spec: InputSpec): boolean {
  if (!Object.prototype.hasOwnProperty.call(params, key)) return false;
  const stored = params[key];
  return !unset(stored) && !sameValue(stored, spec.default);
}

function controllersSwitchingOn(
  key: string, spec: InputSpec, meta: NodeMetadata | null | undefined, specs: Record<string, InputSpec>, params: Record<string, unknown>,
): string[] {
  const show = spec.displayOptions?.show;
  if (!show) return [];
  const changed = Object.keys(show).filter(controller => specs[controller] && isParamChanged(params, controller, specs[controller]));
  if (!changed.length) return [];
  const atDefaults = { ...params };
  for (const controller of changed) delete atDefaults[controller];
  return isNodeInputVisible(key, spec, meta, atDefaults) ? [] : changed;
}

/**
 * The changed parameters that make parameter `key` appear: it is visible now
 * and would not be with them back at their defaults. Choosing "bearer" as the
 * auth mode brings up the token field, and it should come up where the
 * choice was made. Empty for a parameter no change switched on.
 */
export function switchedOnBy(
  key: string, spec: InputSpec, meta: NodeMetadata | null | undefined, params: Record<string, unknown>,
): string[] {
  return controllersSwitchingOn(key, spec, meta, { ...meta?.input_types?.required, ...meta?.input_types?.optional }, params);
}

/**
 * The parameter fields of a node in three layers: shown on the body, under
 * "N more", and under "Advanced". Each layer keeps the catalogue's order.
 * `linked` are the parameters a link feeds, `kept` the ones the user chose to
 * keep on the node. A parameter that a changed parameter switches on is shown.
 */
export function partitionParams(
  meta: NodeMetadata | null | undefined,
  params: Record<string, unknown>,
  linked: readonly string[],
  density: ParamDensity,
  kept: readonly string[] = [],
): ParamLayers {
  const entries = getInteractiveWidgetEntries(meta, params);
  if (density === 'all' || entries.length <= ALWAYS_SHOWN_PARAMS) return { shown: entries, more: [], advanced: [] };
  const required = meta?.input_types?.required ?? {};
  const specs = { ...required, ...meta?.input_types?.optional };
  const layers: ParamLayers = { shown: [], more: [], advanced: [] };
  for (const entry of entries) {
    const { key, spec } = entry;
    if (Object.prototype.hasOwnProperty.call(required, key) || isParamChanged(params, key, spec)
      || linked.includes(key) || kept.includes(key) || controllersSwitchingOn(key, spec, meta, specs, params).length > 0) {
      layers.shown.push(entry);
    } else if (spec.advanced) {
      layers.advanced.push(entry);
    } else {
      layers.more.push(entry);
    }
  }
  return layers;
}

/** The same parameters in the same layers; each rebuild of a node makes fresh lists. */
export function sameParamLayers(a: ParamLayers | undefined, b: ParamLayers | undefined): boolean {
  if (a === b) return true;
  if (!a || !b) return false;
  const same = (x: WidgetEntry[], y: WidgetEntry[]) => x.length === y.length && x.every((entry, index) => entry.key === y[index].key);
  return same(a.shown, b.shown) && same(a.more, b.more) && same(a.advanced, b.advanced);
}

/** The parameters drawn on the body for an expansion state, in the order they are drawn. */
export function drawnParams(layers: ParamLayers, expanded: ParamsExpanded | undefined): WidgetEntry[] {
  if (!expanded) return layers.shown;
  if (expanded === 'more' && layers.more.length > 0) return [...layers.shown, ...layers.more];
  return [...layers.shown, ...layers.more, ...layers.advanced];
}
