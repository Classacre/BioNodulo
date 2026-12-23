// Why a run was not started, in words: the engine's refusal of a workflow
// (POST /api/runs and Retry answer alike), and the errors its check found.
// Loaded when a run is first refused, not when the editor starts.

import type { GraphError, NodeError } from '@bionodulo/contract';
import { ApiError } from '../../api/client';
import i18n from '../../i18n';
import type { ObjectInfo, Workflow } from '../../types';
import { publishEngineErrors, type EngineErrors } from '../issues/engineIssues';
import { refuseAtBlockers } from '../issues/gateRefusal';
import '../../i18n/locales/en-surfaces/runRefusal';

/** Reasons a message names before it stops. */
const NAMED_REASONS = 3;

export interface RunRefusal extends EngineErrors {
  message: string;
  /** Why, one line each. */
  reasons: string[];
}

const isRecord = (value: unknown): value is Record<string, unknown> => Boolean(value) && typeof value === 'object' && !Array.isArray(value);
const lines = (value: unknown): string[] => (Array.isArray(value) ? value.filter((line): line is string => typeof line === 'string') : []);

/** The broken contracts of a semantics refusal, each as "from -> to: what is wrong". */
function contractLines(semantics: unknown): string[] {
  const violations = isRecord(semantics) && Array.isArray(semantics.violations) ? semantics.violations : [];
  return violations.filter(isRecord).map(violation => i18n.t('runRefusal.contract', {
    from: String(violation.producer_node), to: String(violation.consumer_node), what: String(violation.dimension),
    needs: String(violation.required_value), gets: String(violation.observed_value),
  }));
}

/**
 * The engine's refusal, or null when the error is something else. 422: the
 * workflow is not valid, with the errors by node. 400: it holds a definition
 * that cannot run (`blockers`), breaks a data contract (`semantics`), or the
 * engine says why in one text.
 */
export function readRefusal(err: unknown): RunRefusal | null {
  if (!(err instanceof ApiError) || (err.status !== 422 && err.status !== 400)) return null;
  const detail = isRecord(err.body) ? err.body.detail : undefined;
  if (typeof detail === 'string' && detail) return { message: detail, reasons: [] };
  if (!isRecord(detail) || typeof detail.message !== 'string') return null;
  return {
    message: detail.message,
    reasons: [...lines(detail.errors), ...lines(detail.blockers), ...contractLines(detail.semantics)],
    ...(isRecord(detail.node_errors) ? { node_errors: detail.node_errors as Record<string, NodeError[]> } : {}),
    ...(Array.isArray(detail.graph_errors) ? { graph_errors: detail.graph_errors as GraphError[] } : {}),
  };
}

/** What to tell the person: the refusal with its first reasons, or the error's own text. */
export function refusalText(err: unknown): string {
  const refusal = readRefusal(err);
  if (!refusal) return err instanceof Error ? err.message : String(err);
  const named = refusal.reasons.slice(0, NAMED_REASONS).join('; ');
  return named ? `${refusal.message}: ${named}` : refusal.message;
}

/**
 * Lists the engine's errors on the nodes they concern and opens Issues at the
 * first, as the editor's own check does; false when it named none. A run no
 * one pressed is refused without a word: the rows and the marks are there.
 */
export function refuseWithErrors(
  errors: EngineErrors, workflow: Workflow, objectInfo: ObjectInfo, { part = false, quiet = false } = {},
): boolean {
  const issues = publishEngineErrors(workflow, errors, { part });
  if (issues.length === 0) return false;
  if (!quiet) refuseAtBlockers(issues, workflow, objectInfo);
  return true;
}
