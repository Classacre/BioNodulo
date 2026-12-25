// A sample sheet before its runs are sent: each row's workflow is checked as
// it will run. A cell whose text is no value of the input its column sets, and
// an input that a column of the sheet leaves empty, are the sheet's to fix and
// are named by their row and column; Issues lists the open workflow's
// problems, not the sheet's, and opens only for what the workflow itself lacks
// and no column sets. Loaded with the sheet (the dialog and a sheet's press),
// not when the editor starts.

import i18n from '../../i18n';
import { toast } from '../../state/notifications';
import type { ObjectInfo, Workflow } from '../../types';
import { checkGraph } from './graphChecks';
import { recheckGraph, type Issue } from './issuesStore';
import { refuseAtBlockers } from './gateRefusal';
import { gatedBlockers, RUN_GATE_TOAST_ID } from './useRunGate';
import '../../i18n/locales/en-surfaces/issues';

/** A cell whose text is no value of what its column sets, and why. */
export interface RefusedCell {
  column: string;
  text: string;
  reason: string;
}

/** A row of a sample sheet, as it will run. */
export interface GatedSample {
  workflow: Workflow;
  /** Its place among the sheet's rows, from 0. */
  rowIndex?: number;
  name?: string;
  /** The column of the sheet that set a node's parameter, by "<node id>::<parameter>". */
  columns?: Readonly<Record<string, string>>;
  /** The cells that cannot be used, in the order of the columns; the row does not run while there is one. */
  refused?: readonly RefusedCell[];
}

/** What stops one row of a sample sheet and is the sheet's to fix. */
export type SheetRowProblem = {
  /** The row's number in the sheet, from 1. */
  row: number;
  name: string;
} & ({ refused: RefusedCell } | {
  refused?: undefined;
  /** The column that left the input empty, when a column set it. */
  column?: string;
  issue: Issue;
});

/**
 * The blockers of a sample sheet's rows, split by who fixes them: a cell that
 * cannot be used, and an empty input that a column of the sheet sets, or that
 * the open workflow fills and a row does not, are the sheet's (by row, in sheet
 * order); an input the workflow leaves empty and no column sets is the
 * workflow's, listed in Issues.
 */
export function sheetBlockers(samples: readonly GatedSample[], workflow: Workflow, objectInfo: ObjectInfo): {
  rows: SheetRowProblem[];
  workflow: Issue[];
} {
  const own = new Set(gatedBlockers(checkGraph(workflow, objectInfo)).map(issue => issue.id));
  const rows: SheetRowProblem[] = [];
  const ofWorkflow = new Map<string, Issue>();
  samples.forEach((sample, index) => {
    const place = { row: (sample.rowIndex ?? index) + 1, name: sample.name ?? sample.workflow.name };
    rows.push(...(sample.refused ?? []).map(refused => ({ ...place, refused })));
    for (const issue of gatedBlockers(checkGraph(sample.workflow, objectInfo))) {
      const column = !issue.path?.length && issue.nodeId && issue.input ? sample.columns?.[`${issue.nodeId}::${issue.input}`] : undefined;
      if (column === undefined && own.has(issue.id)) ofWorkflow.set(issue.id, issue);
      else rows.push({ ...place, column, issue });
    }
  });
  return { rows, workflow: [...ofWorkflow.values()] };
}

/** A message quotes at most this much of a cell. */
const QUOTED_CELL = 40;

/** One line that names a row's problem: the row, the column when one set the input, the node and the input. */
export function sheetProblemText(problem: SheetRowProblem): string {
  if (problem.refused) {
    const { column, text, reason } = problem.refused;
    const quoted = text.length > QUOTED_CELL ? `${text.slice(0, QUOTED_CELL)}...` : text;
    return i18n.t(text ? 'issues.gate.sheetWrong' : 'issues.gate.sheetEmpty', { row: problem.row, name: problem.name, column, text: quoted, reason });
  }
  const values = {
    row: problem.row, name: problem.name, node: problem.issue.title,
    problem: i18n.t(problem.issue.message.key, problem.issue.message.values),
  };
  return problem.column === undefined
    ? i18n.t('issues.gate.sheetRow', values)
    : i18n.t('issues.gate.sheetCell', { ...values, column: problem.column });
}

/** How many rows' problems a message names; the rest are counted. */
export const SHEET_PROBLEMS_SHOWN = 3;

/** The rows' problems, a line each, as many as a message has room for. */
export function sheetSummary(rows: readonly SheetRowProblem[]): string {
  const lines = rows.slice(0, SHEET_PROBLEMS_SHOWN).map(sheetProblemText);
  if (rows.length > SHEET_PROBLEMS_SHOWN) lines.push(i18n.t('issues.gate.more', { count: rows.length - SHEET_PROBLEMS_SHOWN }));
  return lines.join('\n');
}

/**
 * True when no row of the sheet is stopped. Otherwise a problem of the open
 * workflow is refused as the run gate refuses it, and a problem of the sheet
 * is named by its rows and columns, without an Issues panel that would list
 * nothing.
 */
export function passesSheetGate(run: { workflow: Workflow; samples: readonly GatedSample[] }, objectInfo: ObjectInfo): boolean {
  // The open workflow's own problems are published for the panel and the canvas, as for any press.
  recheckGraph(run.workflow, objectInfo);
  const sheet = sheetBlockers(run.samples, run.workflow, objectInfo);
  if (sheet.workflow.length > 0) {
    refuseAtBlockers(sheet.workflow, run.workflow, objectInfo);
    return false;
  }
  if (sheet.rows.length > 0) {
    toast.warning(i18n.t('issues.gate.sheetRows', { count: new Set(sheet.rows.map(problem => problem.row)).size }), {
      id: RUN_GATE_TOAST_ID, message: sheetSummary(sheet.rows),
    });
    return false;
  }
  toast.dismiss(RUN_GATE_TOAST_ID);
  return true;
}
