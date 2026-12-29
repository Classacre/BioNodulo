import type { InputSpec, NodeMetadata } from '../types';

export interface VisibleInputSpecs {
  required: Record<string, InputSpec>;
  optional: Record<string, InputSpec>;
}

function inputDefault(meta: NodeMetadata | null | undefined, key: string): unknown {
  return (
    meta?.input_types?.required?.[key]?.default
    ?? meta?.input_types?.optional?.[key]?.default
    ?? meta?.input_types?.hidden?.[key]?.default
  );
}

function effectiveParamValue(
  key: string,
  meta: NodeMetadata | null | undefined,
  params: Record<string, unknown>,
): unknown {
  // A value that was cleared is not stored: the step gets the default.
  return params[key] === undefined ? inputDefault(meta, key) : params[key];
}

function valueMatches(actual: unknown, expected: unknown): boolean {
  if (Object.is(actual, expected)) return true;
  if (actual === null || actual === undefined || expected === null || expected === undefined) return false;
  return String(actual) === String(expected);
}

/** Whether every input named in `conditions` has one of the values given for it. */
function conditionsHold(
  conditions: Record<string, unknown>,
  meta: NodeMetadata | null | undefined,
  params: Record<string, unknown>,
): boolean {
  return Object.entries(conditions).every(([controller, expected]) => {
    const actual = effectiveParamValue(controller, meta, params);
    const expectedValues = Array.isArray(expected) ? expected : [expected];
    return expectedValues.some(value => valueMatches(actual, value));
  });
}

export function isNodeInputVisible(
  _name: string,
  spec: InputSpec | undefined,
  meta: NodeMetadata | null | undefined,
  params: Record<string, unknown> = {},
): boolean {
  return conditionsHold(spec?.displayOptions?.show ?? {}, meta, params);
}

/**
 * Whether an input with options takes any text with the values the node has
 * now: BBDuk's reference is one of the tool's own names, or a FASTA file.
 */
export function takesFreeText(
  spec: InputSpec | undefined,
  meta: NodeMetadata | null | undefined,
  params: Record<string, unknown>,
): boolean {
  return spec?.options_when !== undefined && !conditionsHold(spec.options_when, meta, params);
}

function visibleSection(
  section: Record<string, InputSpec> | undefined,
  meta: NodeMetadata | null | undefined,
  params: Record<string, unknown>,
): Record<string, InputSpec> {
  if (!section) return {};
  return Object.fromEntries(
    Object.entries(section).filter(([name, spec]) => isNodeInputVisible(name, spec, meta, params)),
  );
}

export function getVisibleInputSpecs(
  meta: NodeMetadata | null | undefined,
  params: Record<string, unknown> = {},
): VisibleInputSpecs {
  return {
    required: visibleSection(meta?.input_types?.required, meta, params),
    optional: visibleSection(meta?.input_types?.optional, meta, params),
  };
}
