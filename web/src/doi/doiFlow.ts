// The DOI→workflow flow: analyse a paper via the website API, then build the
// suggested workflow LIVE in the editor — summary note first, then each node,
// then edges — so the visitor watches the graph assemble. React-free: the
// editor (features/doi/useDoiFlow.ts) supplies the workflow/UI primitives via
// DoiFlowDeps, which also makes the flow unit-testable with mocked fetches.
import type { ObjectInfo, Workflow, WorkflowNode } from '../types';
import { linkedInputs, newNodeSize } from '../features/canvasInput/placement';
import { sendWithAuthRetry } from '../api/client';
import { isPrivateAiError } from '../utils/privateAi';
import type { PaperTerms } from './paperCost';
import { matchToolToNodeType, slugify, wireSuggestion, type PlacedNode, type SuggestedConnection, type SuggestedNode } from './nodeMatching';
import '../i18n/locales/en-surfaces/doiFlow';

export interface DoiAnalysisPaper {
  title: string;
  authors?: string[];
  doi?: string | null;
  url?: string | null;
  textSource?: 'full_text' | 'abstract';
  textUrl?: string | null;
  limitations?: string[];
  evidenceVersion?: string;
}

export interface DoiAnalysis {
  summary?: string;
  bioinformaticsRelevant?: boolean;
  methodology?: { tools?: string[]; databases?: string[]; pipeline?: string[] };
  workflowSuggestion?: {
    description?: string;
    recommendedNodes?: SuggestedNode[];
    suggestedConnections?: Array<string | SuggestedConnection>;
  };
  paper?: DoiAnalysisPaper;
}

/** The largest PDF the website analyses; it answers a larger one with 413 and the text of doiFlow.pdfTooLarge. */
export const MAX_PDF_BYTES = 4 * 1024 * 1024;

export interface DoiUploadRequest {
  doi: string;
  paperTitle: string;
  /** What the analysis of the PDF costs, when it does. */
  cost?: string;
  /** Why the file chosen before was not taken. */
  refusal?: string;
  onFile: (file: File) => void;
  onCancel: () => void;
}

export interface DoiFlowDeps {
  objectInfo: ObjectInfo;
  signedIn: boolean;
  /** Asks the person first when the analysis costs credits of their team (paperCost.ts). Null: not now. */
  agreeToCost: (doi: string) => Promise<PaperTerms | null>;
  /** Asks again before a PDF is sent for which no cost was shown. */
  agreeToUploadCost: (doi: string) => Promise<PaperTerms & { agreed: boolean }>;
  /** Makes a reload of the page read the paper again. */
  restoreLink: () => void;
  /** Create a DB-backed cloud tab (POST /api/workflows + open). Throws on failure. */
  createCloudTab: (name: string) => Promise<void>;
  /** Append a local (unsaved) tab and focus it. */
  addLocalTab: (name: string) => void;
  renameActive: (name: string) => void;
  /** Throws when the flow's tab was closed (it reads the open tabs as they are now). */
  assertTargetTabOpen: () => void;
  setWorkflow: (updater: (wf: Workflow) => Workflow) => void;
  /** What comes next into the tab is the AI's reading of the paper: the audit log is told. */
  noteAssistant?: () => void;
  /** Explicit final save for DB-backed tabs, including if the user changed tabs. */
  persistWorkflow?: () => Promise<void>;
  /**
   * Frames the flow's tab once the canvas shows the nodes of its next change:
   * asked for just before the last nodes are added, it frames the finished graph.
   */
  frameWorkflow: () => void;
  setUploadRequest: (req: DoiUploadRequest | null) => void;
  /** Append a line to the translucent progress overlay (empty string clears). */
  onProgress: (line: string) => void;
  onAnalysisMetrics?: (metrics: { model?: string; inputTokens?: number; outputTokens?: number }) => void;
  notify: {
    loading: (title: string, id: string) => void;
    success: (title: string, id?: string, message?: string) => void;
    info: (title: string, id?: string, message?: string) => void;
    error: (title: string, id?: string, message?: string) => void;
    dismiss: (id: string) => void;
    guestBanner: () => void;
  };
  t: (key: string, opts?: Record<string, unknown>) => string;
  /** Injectable for tests; defaults to window fetch against the website API. */
  fetchImpl?: typeof fetch;
  /** Injectable for tests; stage pacing in ms. */
  stageDelayMs?: number;
}

const TOAST_ID = 'doi-flow';
const WEBSITE_API = '/api';

const NOTE_SIZE = { width: 320, height: 180 };

function sleep(ms: number): Promise<void> {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

type AnalyzeOutcome =
  | { kind: 'ok'; analysis: DoiAnalysis }
  | { kind: 'needsUpload'; paper: DoiAnalysisPaper }
  | { kind: 'fail'; message: string; detail?: string };

/** The website's own words for an error, as one line: those of private AI always, others only with a status that is about the file. */
function errorDetail(error: unknown, aboutTheFile: boolean): string | undefined {
  if (typeof error !== 'string' || !(aboutTheFile || isPrivateAiError(error))) return undefined;
  return Array.from(error, char => {
    const code = char.charCodeAt(0);
    return code < 32 || code === 127 ? ' ' : char;
  }).join('').trim().slice(0, isPrivateAiError(error) ? 600 : 200);
}

function outcomeFromPayload(status: number, value: unknown, doi: string): AnalyzeOutcome {
  const body = value && typeof value === 'object' ? value as Record<string, unknown> : {};
  if (status === 409 && body.needsUpload === true) {
    const paper = body.paper && typeof body.paper === 'object' ? body.paper as DoiAnalysisPaper : { title: doi };
    return { kind: 'needsUpload', paper };
  }
  if (status < 200 || status >= 300) {
    return { kind: 'fail', message: `http-${status}`, detail: errorDetail(body.error, false) };
  }
  if (!body.result || typeof body.result !== 'object') return { kind: 'fail', message: 'bad-response' };
  return { kind: 'ok', analysis: body.result as DoiAnalysis };
}

async function readAnalysisStream(
  response: Response,
  doi: string,
  onEvent: (event: Record<string, unknown>) => void,
  signal: AbortSignal,
  onChunk: () => void,
): Promise<AnalyzeOutcome> {
  if (!response.body) return { kind: 'fail', message: 'bad-response' };
  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = '';
  let pendingCR = false;
  let final: AnalyzeOutcome | null = null;
  const cancel = () => { void reader.cancel(); };
  signal.addEventListener('abort', cancel, { once: true });
  const append = (text: string) => {
    for (const char of text) {
      if (pendingCR) {
        buffer += '\n';
        pendingCR = false;
        if (char === '\n') continue;
      }
      if (char === '\r') pendingCR = true;
      else buffer += char;
    }
    if (buffer.length > 1_000_000) throw new Error('oversized-event');
  };
  const frame = (raw: string) => {
    const data = raw.split('\n').filter(line => line.startsWith('data:')).map(line => line.slice(5).trimStart()).join('\n');
    if (!data) return;
    const event = JSON.parse(data) as Record<string, unknown>;
    if (!event || typeof event !== 'object') throw new Error('invalid-event');
    if (event.type === 'final') {
      if (typeof event.status !== 'number') throw new Error('invalid-final');
      final = outcomeFromPayload(event.status, event.payload, doi);
    } else {
      onEvent(event);
    }
  };
  try {
    while (true) {
      if (signal.aborted) throw new DOMException('Aborted', 'AbortError');
      const { value, done } = await reader.read();
      if (signal.aborted) throw new DOMException('Aborted', 'AbortError');
      if (done) break;
      onChunk();
      append(decoder.decode(value, { stream: true }));
      let boundary = buffer.indexOf('\n\n');
      while (boundary >= 0) {
        frame(buffer.slice(0, boundary));
        if (final) return final;
        buffer = buffer.slice(boundary + 2);
        boundary = buffer.indexOf('\n\n');
      }
    }
    append(decoder.decode());
    if (pendingCR) buffer += '\n';
    if (buffer.trim()) frame(buffer);
    return final ?? { kind: 'fail', message: 'bad-response' };
  } finally {
    signal.removeEventListener('abort', cancel);
    try { await reader.cancel(); } catch { /* stream already closed */ }
    reader.releaseLock();
  }
}

/** Has the website refuse the paper when it is not private AI that would read it: the plan ended, or another team is chosen by now. */
const ONLY_PRIVATE_AI = { 'x-private-ai': 'required' };

async function callAnalyze(
  fetchImpl: typeof fetch,
  doi: string,
  onlyPrivate: boolean,
  onEvent: (event: Record<string, unknown>) => void,
): Promise<AnalyzeOutcome> {
  const controller = new AbortController();
  let timedOut = false;
  let idleTimer: ReturnType<typeof setTimeout> | undefined;
  const totalTimer = setTimeout(() => { timedOut = true; controller.abort(); }, 270_000);
  const resetIdle = (ms = 35_000) => {
    clearTimeout(idleTimer);
    idleTimer = setTimeout(() => { timedOut = true; controller.abort(); }, ms);
  };
  resetIdle(90_000);
  let res: Response;
  try {
    res = await fetchImpl(`${WEBSITE_API}/ai/analyze`, {
      method: 'POST',
      headers: { 'content-type': 'application/json', accept: 'text/event-stream', ...(onlyPrivate ? ONLY_PRIVATE_AI : {}) },
      body: JSON.stringify({ doi }),
      signal: controller.signal,
    });
    resetIdle();
    if ((res.headers.get('content-type') || '').includes('text/event-stream')) {
      // Heartbeat comments still reset the idle timer because they arrive as bytes.
      return await readAnalysisStream(res, doi, onEvent, controller.signal, resetIdle);
    }
    const body = await res.json().catch(() => null);
    return outcomeFromPayload(res.status, body, doi);
  } catch {
    return { kind: 'fail', message: timedOut ? 'timeout' : 'network' };
  } finally {
    clearTimeout(totalTimer);
    clearTimeout(idleTimer);
  }
}

async function callUpload(
  fetchImpl: typeof fetch,
  doi: string,
  file: File,
  onlyPrivate: boolean,
): Promise<AnalyzeOutcome> {
  const form = new FormData();
  form.append('file', file);
  form.append('doi', doi);
  const controller = new AbortController();
  let timedOut = false;
  const timer = setTimeout(() => { timedOut = true; controller.abort(); }, 270_000);
  try {
    // The session can have run out while the person looked for the file.
    const res = await sendWithAuthRetry(() => fetchImpl(`${WEBSITE_API}/ai/upload`, {
      method: 'POST', body: form, signal: controller.signal, ...(onlyPrivate ? { headers: ONLY_PRIVATE_AI } : {}),
    }));
    if (!res.ok) {
      const body = (await res.json().catch(() => null)) as { error?: unknown } | null;
      return { kind: 'fail', message: `upload-http-${res.status}`, detail: errorDetail(body?.error, [400, 413, 422, 429].includes(res.status)) };
    }
    const body = (await res.json().catch(() => null)) as { result?: DoiAnalysis } | null;
    if (!body?.result) return { kind: 'fail', message: 'bad-response' };
    return { kind: 'ok', analysis: body.result };
  } catch {
    return { kind: 'fail', message: timedOut ? 'upload-timeout' : 'network' };
  } finally {
    clearTimeout(timer);
  }
}

function makeNoteNode(text: string, position: [number, number], idSuffix: string, title?: string, size?: { width: number; height: number }): WorkflowNode {
  return {
    id: `doi-note-${idSuffix}`,
    type: 'note',
    position,
    params: { text },
    ...(title || size ? { ui: { ...(title ? { title } : {}), ...size } } : {}),
  };
}

function failureMessageKey(message: string): string {
  if (message === 'network') return 'doiFlow.errorNetwork';
  if (message === 'timeout') return 'doiFlow.errorNetwork';
  if (message === 'upload-timeout') return 'doiFlow.errorNetwork';
  if (message.endsWith('http-401')) return 'doiFlow.errorSignIn';
  if (message === 'upload-http-429') return 'doiFlow.errorQuota';
  if (message.startsWith('http-429')) return 'doiFlow.errorQuota';
  if (message.startsWith('http-404')) return 'doiFlow.errorNotFound';
  return 'doiFlow.errorGeneric';
}

/**
 * Run the full flow for one DOI. Resolves when the workflow is built (or the
 * visitor has been informed why it could not be).
 */
export async function runDoiFlow(doi: string, deps: DoiFlowDeps): Promise<void> {
  const { notify, t } = deps;
  const fetchImpl = deps.fetchImpl ?? fetch;
  const stageDelay = deps.stageDelayMs ?? 400;
  const progress = (key: string) => deps.onProgress(t(key));

  progress('doiFlow.stepStart');
  // Before there is a tab: a person who says not now is left with nothing.
  let terms = await deps.agreeToCost(doi);
  if (!terms) {
    deps.onProgress('');
    notify.dismiss(TOAST_ID);
    return;
  }
  notify.loading(t('doiFlow.analyzing'), TOAST_ID);

  // --- Tab: DB-backed when signed in (auto-save persists the build), local
  // otherwise, with a persistent sign-in-to-save hint.
  let cloudTab = false;
  if (deps.signedIn) {
    try {
      await deps.createCloudTab(t('doiFlow.tabAnalysing'));
      cloudTab = true;
    } catch {
      cloudTab = false;
    }
  }
  if (!cloudTab) {
    deps.addLocalTab(t('doiFlow.tabAnalysing'));
    if (!deps.signedIn) notify.guestBanner();
  }

  // --- Analysis, with the closed-access detour through PDF upload.
  progress('doiFlow.stepAnalyze');
  let outcome = await callAnalyze(fetchImpl, doi, terms.private === true, event => {
    if (event.type === 'stage') {
      const stages: Record<string, string> = {
        resolve: 'doiFlow.stepResolve',
        fetch_text: 'doiFlow.stepRead',
        analyze: 'doiFlow.stepAnalyze',
      };
      const stage = stages[String(event.stage)];
      if (stage) progress(stage);
    } else if (event.type === 'model' && typeof event.model === 'string') {
      deps.onAnalysisMetrics?.({ model: event.model.slice(0, 100) });
      deps.onProgress(`${t('doiFlow.stepModel')}: ${event.model.slice(0, 100)}`);
    } else if (event.type === 'tokens') {
      deps.onAnalysisMetrics?.({
        inputTokens: typeof event.inputTokens === 'number' ? event.inputTokens : undefined,
        outputTokens: typeof event.outputTokens === 'number' ? event.outputTokens : undefined,
      });
    }
    // Reasoning deltas are provider-internal and never displayed.
  });
  if (outcome.kind === 'needsUpload') {
    progress('doiFlow.stepNeedPdf');
    const shown = terms;
    const uploaded = await new Promise<AnalyzeOutcome>((resolve) => {
      const upload = async (file: File) => {
        if (!terms?.uploadCost) {
          const { agreed, ...now } = await deps.agreeToUploadCost(doi);
          terms = now;
          if (!agreed) {
            // Back to the window, which names the cost now.
            deps.setUploadRequest({ ...request, cost: now.uploadCost });
            return;
          }
        }
        progress('doiFlow.stepAnalyzeUpload');
        resolve(await callUpload(fetchImpl, doi, file, terms.private === true));
      };
      const request: DoiUploadRequest = {
        doi,
        paperTitle: outcome.kind === 'needsUpload' ? outcome.paper.title ?? doi : doi,
        cost: shown.uploadCost,
        onFile: (file) => {
          if (file.size > MAX_PDF_BYTES) {
            // Nothing was sent: another file can still be chosen.
            deps.setUploadRequest({ ...request, refusal: t('doiFlow.pdfTooLarge') });
            return;
          }
          deps.setUploadRequest(null);
          void upload(file);
        },
        onCancel: () => {
          deps.setUploadRequest(null);
          resolve({ kind: 'fail', message: 'upload-cancelled' });
        },
      };
      deps.setUploadRequest(request);
    });
    outcome = uploaded;
  }

  if (outcome.kind === 'fail') {
    deps.onProgress(''); // clear the overlay
    deps.renameActive(outcome.message === 'upload-cancelled'
      ? t('doiFlow.tabCancelled')
      : t('doiFlow.errorNoteTitle'));
    if (outcome.message === 'upload-cancelled') {
      notify.dismiss(TOAST_ID);
      return;
    }
    const signIn = outcome.message.endsWith('http-401');
    if (signIn) deps.restoreLink();
    const failureHint = outcome.detail || t(signIn ? 'doiFlow.errorSignInHint'
      : outcome.message === 'upload-timeout' ? 'doiFlow.uploadTimeoutHint' : 'doiFlow.errorHint');
    // An error of private AI says itself what happened and what to do next.
    const ownWords = isPrivateAiError(outcome.detail);
    notify.error(
      t(ownWords ? 'doiFlow.errorGeneric' : failureMessageKey(outcome.message)),
      TOAST_ID,
      failureHint,
    );
    deps.frameWorkflow();
    deps.setWorkflow((wf) => ({
      ...wf,
      nodes: [
        ...wf.nodes,
        makeNoteNode(
          ownWords ? failureHint : `${t(signIn ? 'doiFlow.errorSignIn' : 'doiFlow.errorNote')}\n\n${failureHint}`,
          [100, 100],
          'error',
          t('doiFlow.errorNoteTitle'),
        ),
      ],
    }));
    return;
  }

  if (outcome.kind !== 'ok') return; // unreachable — 'fail' returns above
  const analysis: DoiAnalysis = outcome.analysis;
  const paperTitle = analysis.paper?.title || doi;
  const suggestion: NonNullable<DoiAnalysis['workflowSuggestion']> = analysis.workflowSuggestion ?? {};
  const recommended: SuggestedNode[] = suggestion.recommendedNodes ?? [];

  // A save can come between any two of these, and each has to say whose work it is.
  const renameByAi = (name: string) => { deps.noteAssistant?.(); deps.renameActive(name); };
  const buildByAi: typeof deps.setWorkflow = updater => { deps.noteAssistant?.(); deps.setWorkflow(updater); };

  // --- Not bioinformatics / nothing to build: say so, visibly, and stop.
  if (analysis.bioinformaticsRelevant === false || recommended.length === 0) {
    deps.onProgress('');
    const notBio = analysis.bioinformaticsRelevant === false;
    notify.info(
      notBio
        ? t('doiFlow.notBioTitle')
        : t('doiFlow.noWorkflowTitle'),
      TOAST_ID,
      paperTitle,
    );
    renameByAi(paperTitle);
    deps.frameWorkflow();
    buildByAi((wf) => ({
      ...wf,
      nodes: [
        ...wf.nodes,
        makeNoteNode(
          notBio
            ? t('doiFlow.notBioNote')
            : t('doiFlow.noWorkflowNote'),
          [100, 100],
          'inform',
          paperTitle,
        ),
      ],
    }));
    return;
  }

  // --- Build live: title, summary note, staged nodes at dagre positions,
  // staged edges. Only explicit, valid suggested connections become edges;
  // matching port types alone do not establish a valid scientific workflow.
  renameByAi(paperTitle);
  notify.loading(t('doiFlow.building'), TOAST_ID);
  progress('doiFlow.stepPlan');

  const planned = recommended.map((rec, i) => {
    const match = matchToolToNodeType(rec.name, deps.objectInfo, rec.nodeType);
    const node: WorkflowNode = {
      id: slugify(rec.name, i),
      type: match.type,
      position: [0, 0], // laid out below
      params: match.fellBackToNote ? { text: `${rec.name}\n\n${rec.reason}` } : {},
      ...(rec.name ? { ui: { title: rec.name } } : {}),
    };
    return { node, label: rec.name } satisfies PlacedNode;
  });

  const allEdges = wireSuggestion(planned, suggestion.suggestedConnections ?? [], deps.objectInfo);
  const matchedCount = planned.filter(p => p.node.type !== 'note').length;
  const unmatched = planned.filter(p => p.node.type === 'note').map(p => p.label);
  const unconnected = planned.filter(p => p.node.type !== 'note')
    .filter(p => !allEdges.some(edge => edge.to.node === p.node.id || edge.from.node === p.node.id))
    .map(p => p.label);

  // dagre is loaded with the first DOI import, not with the editor.
  const { dagreLayout } = await import('../utils/dagreLayout');
  const positions = dagreLayout(
    planned.map(({ node }) => ({
      id: node.id,
      ...newNodeSize(node, deps.objectInfo[node.type], linkedInputs(allEdges, node.id)),
    })),
    allEdges.map((e) => ({ from: e.from.node, to: e.to.node })),
    { direction: 'LR', nodeSep: 60, rankSep: 140 },
  );
  let minX = Infinity;
  let minY = Infinity;
  for (const pos of positions.values()) {
    minX = Math.min(minX, pos.x);
    minY = Math.min(minY, pos.y);
  }
  if (!Number.isFinite(minX)) minX = 100;
  if (!Number.isFinite(minY)) minY = 260;
  for (const p of planned) {
    const pos = positions.get(p.node.id);
    if (pos) p.node.position = [pos.x, pos.y];
  }

  const summaryText = [
    paperTitle,
    `DOI: ${analysis.paper?.doi || doi}`,
    analysis.paper?.authors?.length ? `Authors: ${analysis.paper.authors.join(', ')}` : '',
    analysis.paper?.textSource ? `Evidence source: ${analysis.paper.textSource === 'full_text' ? 'full text' : 'abstract only'}` : '',
    analysis.paper?.textUrl ? `Source: ${analysis.paper.textUrl}` : '',
    analysis.paper?.limitations?.length ? `Limits: ${analysis.paper.limitations.join('; ')}` : '',
    (analysis.summary || '').trim(),
    suggestion.description ? `Suggested approach: ${suggestion.description}` : '',
    analysis.methodology?.pipeline?.length ? `Paper methods:\n${analysis.methodology.pipeline.map((step, i) => `${i + 1}. ${step}`).join('\n')}` : '',
    `Registered tool coverage: ${matchedCount}/${planned.length} suggested steps. Tool parameters use defaults, not experimental settings extracted from this paper. Supply required files and verify design, contrast, and other parameters where applicable before running.`,
    unmatched.length ? `Unmatched suggestions (shown as notes): ${unmatched.join(', ')}` : '',
    unconnected.length ? `Unconnected steps (no incoming or outgoing valid suggested connection): ${unconnected.join(', ')}` : '',
    recommended.length ? `Why these steps:\n${recommended.map(rec => `- ${rec.name}: ${rec.reason || 'No rationale supplied'}`).join('\n')}` : '',
  ]
    .filter(Boolean)
    .join('\n');
  if (summaryText.trim()) {
    buildByAi((wf) => ({
      ...wf,
      nodes: [
        ...wf.nodes,
        makeNoteNode(
          summaryText,
          [minX, minY - (NOTE_SIZE.height + 60)],
          'summary',
          t('doiFlow.summaryNoteTitle'),
          NOTE_SIZE,
        ),
      ],
    }));
    await sleep(stageDelay);
  }

  for (const [index, p] of planned.entries()) {
    // Progress text carries the node name: build it directly, not via t().
    deps.onProgress(`${t('doiFlow.stepAdding')} ${p.label}…`);
    // The links that follow do not move the graph's edges: the last node is where it is framed.
    if (index === planned.length - 1) deps.frameWorkflow();
    buildByAi((wf) => ({ ...wf, nodes: [...wf.nodes, p.node] }));
    await sleep(stageDelay);
  }

  if (allEdges.length) {
    progress('doiFlow.stepWiring');
  }
  for (const edge of allEdges) {
    buildByAi((wf) => ({ ...wf, edges: [...wf.edges, edge] }));
    await sleep(Math.max(150, Math.round(stageDelay * 0.6)));
  }

  deps.assertTargetTabOpen(); // The DOI tab may have been closed during the staged build.
  if (cloudTab) progress('doiFlow.stepSaving');
  try {
    await deps.persistWorkflow?.();
  } catch {
    notify.error(
      t('doiFlow.saveFailedTitle'),
      TOAST_ID,
      t('doiFlow.saveFailedHint'),
    );
    return;
  }
  deps.onProgress('');
  if (matchedCount === 0) {
    notify.info(
      t('doiFlow.noMatchedToolsTitle'),
      TOAST_ID,
      t('doiFlow.noMatchedToolsMessage'),
    );
  } else {
    notify.success(
      t('doiFlow.doneTitle'),
      TOAST_ID,
      t('doiFlow.doneMessage'),
    );
  }
}
