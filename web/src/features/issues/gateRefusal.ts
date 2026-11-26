// What a press refused at its blockers shows: Issues opens, a message says
// how many problems there are, names the first and offers to show it, the
// ports that need a link pulse, and the first blocker is brought into view
// when the canvas left beside the panel does not show it. Loaded when a
// press is first refused, not when the editor starts.

import { getDefaultStore } from 'jotai';
import i18n from '../../i18n';
import { toast } from '../../state/notifications';
import type { ObjectInfo, Workflow } from '../../types';
import { openPanel } from '../layout/layoutActions';
import { shellLayoutAtom } from '../layout/shellLayout';
import { issueSubgraphTitles, issueViewId, type Issue } from './issuesStore';
import { locateNode } from './locateNode';
import { RUN_GATE_TOAST_ID } from './useRunGate';
import '../../i18n/locales/en-surfaces/issues';

const store = getDefaultStore();

/** Makes the ports that need a link pulse once, so the eye finds them. */
function pulseIssuePorts(): void {
  if (window.matchMedia?.('(prefers-reduced-motion: reduce)').matches) return;
  requestAnimationFrame(() => {
    for (const port of document.querySelectorAll<HTMLElement>('.bio-handle[data-issue]')) {
      if (typeof port.animate === 'function') {
        port.animate([{ scale: '1' }, { scale: '1.9' }, { scale: '1' }], { duration: 650, easing: 'ease-out' });
      }
    }
  });
}

/** How many frames the shell gets to lay out the opened panel (and the canvas to recentre in it) before the canvas is read. */
const LAYOUT_FRAMES = 4;

function afterFrames(count: number, then: () => void): void {
  if (count <= 0) then();
  else requestAnimationFrame(() => afterFrames(count - 1, then));
}

/** The part of the canvas no docked panel lies over, in the window's coordinates. */
function openCanvas(): DOMRect | null {
  const canvas = document.querySelector('.react-flow')?.getBoundingClientRect();
  if (!canvas) return null;
  const { left, right } = store.get(shellLayoutAtom).insets;
  return new DOMRect(canvas.left + left, canvas.top, Math.max(0, canvas.width - left - right), canvas.height);
}

/** Whether the issue's node, or the subgraph node that holds it on the level shown, lies wholly in the open canvas. */
function inSight(issue: Issue): boolean {
  const area = openCanvas();
  const path = issue.path ?? [];
  const viewIds = [issueViewId(issue), ...path.map((_, index) => path.slice(0, index + 1).join('.')).reverse()];
  const drawn = Array.from(document.querySelectorAll<HTMLElement>('.react-flow__node'));
  const element = viewIds.map(id => drawn.find(node => node.dataset.id === id)).find(found => found !== undefined);
  if (!area || !element) return false;
  const box = element.getBoundingClientRect();
  return box.width > 0 && box.left >= area.left && box.right <= area.right && box.top >= area.top && box.bottom <= area.bottom;
}

/**
 * Once Issues is open, brings the first blocker on screen when the canvas
 * left beside the panel does not show it (a narrow window, a graph wider
 * than the canvas): the person sees what the message is about.
 */
function revealFirstBlocker(issue: Issue | undefined): void {
  const nodeId = issue?.nodeId;
  if (!issue || !nodeId) return;
  afterFrames(LAYOUT_FRAMES, () => {
    if (!inSight(issue)) void locateNode({ nodeId, path: issue.path });
  });
}

/**
 * Refuses a press at `blockers` (of `workflow`, the open one): Issues opens,
 * a message names the first and offers to show it, the ports that need a
 * link pulse, and the first is brought into view.
 */
export function refuseAtBlockers(blockers: Issue[], workflow: Workflow, objectInfo: ObjectInfo): void {
  openPanel('issues');
  // The message says what the first problem is and offers to show it.
  const first = blockers[0];
  const firstNode = first.nodeId;
  const lines = [blockerText(first, workflow, objectInfo)];
  if (blockers.length > 1) lines.push(i18n.t('issues.gate.more', { count: blockers.length - 1 }));
  toast.warning(i18n.t('issues.gate.fixToRun', { count: blockers.length }), {
    id: RUN_GATE_TOAST_ID,
    message: lines.join('\n'),
    actions: firstNode ? [{
      label: i18n.t('issues.locate'), dismiss: true,
      onClick: () => { void locateNode({ nodeId: firstNode, path: first.path }); },
    }] : undefined,
  });
  pulseIssuePorts();
  revealFirstBlocker(first);
}

/** What the gate's message says of a blocker: where it is (a subgraph names itself), the node and the problem. */
function blockerText(issue: Issue, workflow: Workflow, objectInfo: ObjectInfo): string {
  const node = [...issueSubgraphTitles(issue, workflow, objectInfo), issue.title].join(' › ');
  return `${node}: ${i18n.t(issue.message.key, issue.message.values)}`;
}

