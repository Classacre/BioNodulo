import { useState, useRef, useEffect, useLayoutEffect, useCallback } from 'react';
import { useAtomValue, useSetAtom } from 'jotai';
import { useTranslation } from 'react-i18next';
import Icon from '../ui/Icon';
import { Dialog } from '../ui/Dialog';
import { Menu, type MenuItem } from '../ui/Menu';
import type { RoomContent } from '../../collab/yjsDoc';
import type { Workflow } from '../../types';
import { apiGet, ApiError } from '../../api/client';
import { streamAIChat, type AIChatStep } from '../../api/aiChat';
import { getCommandContext } from '../../commands/context';
import { promptDialog } from '../../state/dialogs';
import { logError } from '../../state/logging';
import { toast } from '../ui';
import { renderMarkdownToHtml } from '../../utils/markdown';
import { getMcpRuntime } from '../../mcp/runtime';
import { cloudConfigAtom } from '../../state/appAtoms';
import { cloudInviteSessionAtom } from '../../auth/inviteSession';
import { browserStorageKey, resolveBrowserStorageScope } from '../../utils/browserStorageScope';
import { claimAssistantRun } from '../../features/runs/runSubmission';
import { IDLE_ASSISTANT_REPLY, MIN_CANVAS_WIDTH, assistantReplyAtom } from '../../features/layout/dockLayout';
import { RAIL_WIDTH } from '../../features/layout/shellLayout';
import { workflowDocuments } from '../../features/workflow/documents';
import { framesFromLegacyGroups } from '../../features/workflow/legacyGroups';
import {
  AI_DRAWER_DEFAULT_WIDTH,
  clampDrawerWidth,
  filterSkills,
  runProposalNotes,
  runProposalOf,
  type RunProposal,
  type RunProposalOutcome,
  type SkillSummary,
} from '../../utils/aiAssistant';
import { hideSecrets } from '../../utils/secretInputs';
import { AssistantDataNote } from './AssistantDataNote';
import {
  holdRunProposalDecisions,
  markRunProposalLive,
  RunProposalCard,
  runProposalDecision,
  runProposalState,
  useRunProposals,
  type RetryRun,
  type RunProposalState,
} from './AssistantRunProposal';
import '../../i18n/locales/en-surfaces/aiWorkflow';

/** An open workflow tab, as the assistant names it. */
interface WorkflowTabRef {
  id: string;
  name: string;
}

interface AIWorkflowModalProps {
  presentationHidden?: boolean;
  /** Receives the docked drawer's element while it is mounted (not the popped-out window). */
  drawerRef?: (element: HTMLElement | null) => void;
  /** The widest the docked drawer may be: what the editor's layout leaves it beside the canvas. */
  maxDrawerWidth?: number;
  workflow: Workflow;
  /** The open tabs: a proposal made for another workflow names it and offers to bring its tab on screen. */
  workflowTabs?: readonly WorkflowTabRef[];
  onShowWorkflow?: (id: string) => void;
  onClose: () => void;
  /**
   * Applies a proposal; `madeFrom` is the workflow it was made from, when that
   * is known. An answer of false says that it was not applied.
   */
  onApplyWorkflow: (wf: Workflow, madeFrom?: RoomContent) => boolean | void | Promise<boolean | void>;
  /** The Runs panel's re-run: a re-run the assistant proposed is started through it. */
  onRetryRun?: RetryRun;
}

interface ChatStep extends Omit<AIChatStep, 'workflow'> {
  workflow?: Workflow;
  /**
   * The workflow on screen when the message was sent, the one a proposal is
   * made for and may be applied to (or, for a proposed run, run). Saved with
   * the step; steps saved before it was recorded belong to whichever workflow
   * they are shown on.
   */
  proposedFor?: WorkflowTabRef;
  /**
   * What the workflow held when the message was sent, the state a proposal's
   * changes are changes of: others may have changed the workflow by the time
   * it is applied in a shared session. Saved with the step while it is small.
   */
  madeFrom?: RoomContent;
  /** A run the assistant proposed: the key its card is known by in the page it arrived in. */
  runProposalKey?: string;
  /** What the person did with that proposal; the next message to the model says so. */
  runProposalOutcome?: RunProposalOutcome;
}

interface ChatTurn {
  /** Stable React key; turns are only ever appended or truncated. */
  id: string;
  role: 'user' | 'assistant';
  content?: string;
  steps?: ChatStep[];
  model?: string;
  /** Attachments sent with a user turn. Only the names survive a reload. */
  files?: Array<AttachedFile | AttachmentName>;
  /** Backend/network failure marker: renders the muted error bubble instead of
   *  markdown. `content` carries the raw error message. */
  isError?: boolean;
  streaming?: boolean;
  startedAt?: number;
  lastActivityAt?: number;
}

interface AttachedFile {
  name: string;
  mime_type: string;
  content: string; // base64
}

type AttachmentName = Omit<AttachedFile, 'content'>;

function hasContent(file: AttachedFile | AttachmentName): file is AttachedFile {
  return typeof (file as Partial<AttachedFile>).content === 'string';
}

interface ChatSession {
  id: string;
  name: string;
  turns: ChatTurn[];
  createdAt: number;
  /** When the session was last opened or sent to; sessions saved before this field use createdAt. */
  usedAt?: number;
}

const STORAGE_KEY = 'bionodulo-ai-sessions';
const DRAWER_WIDTH_KEY = 'bionodulo.ai.drawerWidth';
const MAX_FILE_SIZE = 5 * 1024 * 1024; // 5MB
// The backend refuses (422) more files or a longer message or history entry.
const MAX_ATTACHMENTS = 5;
const MAX_MESSAGE_CHARS = 200_000;
// localStorage holds about 5 MB per origin. Streaming replies change the
// sessions on every token, so writes are batched, and what is written is
// bounded: attachment bytes never, oversized tool payloads and proposals only
// in summary, and only the most recently used sessions and the newest turns.
const SAVE_INTERVAL_MS = 500;
const MAX_SAVED_SESSIONS = 30;
const MAX_SAVED_TURNS = 100;
const MAX_SAVED_PAYLOAD_CHARS = 20_000;
// The existing mobile media query collapses the drawer to full-width at this
// breakpoint; below it the saved/inline width must not apply.
const DRAWER_FULL_WIDTH_BREAKPOINT = 768;

const QUICK_PROMPTS: { id: string; labelKey: string; promptKey: string }[] = [
  { id: 'summary', labelKey: 'aiWorkflow.quickPrompts.summary.label', promptKey: 'aiWorkflow.quickPrompts.summary.prompt' },
  { id: 'failure', labelKey: 'aiWorkflow.quickPrompts.failure.label', promptKey: 'aiWorkflow.quickPrompts.failure.prompt' },
  { id: 'missingQc', labelKey: 'aiWorkflow.quickPrompts.missingQc.label', promptKey: 'aiWorkflow.quickPrompts.missingQc.prompt' },
  { id: 'nextStep', labelKey: 'aiWorkflow.quickPrompts.nextStep.label', promptKey: 'aiWorkflow.quickPrompts.nextStep.prompt' },
];

function loadSessions(key: string | null, interruptedLabel: string): ChatSession[] {
  if (!key) return [];
  try {
    const raw = localStorage.getItem(key);
    if (raw) return (JSON.parse(raw) as ChatSession[]).map(session => ({
      ...session,
      turns: session.turns.map(saved => {
        // Turns saved before turns had ids get one now.
        const turn = { ...saved, id: saved.id || makeId() };
        return turn.streaming
          ? { ...turn, streaming: false, steps: [...(turn.steps || []), { type: 'status', content: interruptedLabel }] }
          : turn;
      }),
    }));
  } catch { /* ignore */ }
  return [];
}

function jsonLength(value: unknown): number {
  try { return JSON.stringify(value)?.length ?? 0; } catch { return Infinity; }
}

function savedStep(step: ChatStep): ChatStep {
  if (step.workflow && jsonLength(step.workflow) > MAX_SAVED_PAYLOAD_CHARS) {
    // The description stays; Apply needs the live proposal.
    const { workflow: _workflow, madeFrom: _madeFrom, ...rest } = step;
    return rest;
  }
  if (step.madeFrom && jsonLength(step.madeFrom) > MAX_SAVED_PAYLOAD_CHARS) {
    // The proposal can still be applied; a shared session asks before it replaces the workflow with it.
    const { madeFrom: _madeFrom, ...rest } = step;
    return rest;
  }
  if (step.result && jsonLength(step.result) > MAX_SAVED_PAYLOAD_CHARS) {
    // Keep what the outcome label reads; drop the payload.
    const inner = step.result.result;
    const innerStatus = inner && typeof inner === 'object' ? (inner as Record<string, unknown>).status : undefined;
    return { ...step, result: { status: step.result.status, ...(innerStatus !== undefined ? { result: { status: innerStatus } } : {}) } };
  }
  if (step.arguments && jsonLength(step.arguments) > MAX_SAVED_PAYLOAD_CHARS) {
    return { ...step, arguments: {} };
  }
  return step;
}

function savedTurn(turn: ChatTurn): ChatTurn {
  return {
    ...turn,
    ...(turn.files ? { files: turn.files.map(({ name, mime_type }) => ({ name, mime_type })) } : {}),
    ...(turn.steps ? { steps: turn.steps.map(savedStep) } : {}),
  };
}

/**
 * The sessions that fit in storage: the most recently used ones, always
 * including the open one, in list order. The rest stay listed while the chat is open.
 */
function sessionsToKeep(sessions: ChatSession[], activeId: string): { kept: ChatSession[]; dropped: ChatSession[] } {
  if (sessions.length <= MAX_SAVED_SESSIONS) return { kept: sessions, dropped: [] };
  const lastUse = (session: ChatSession) => (session.id === activeId ? Infinity : session.usedAt ?? session.createdAt ?? 0);
  const keep = new Set([...sessions].sort((a, b) => lastUse(b) - lastUse(a)).slice(0, MAX_SAVED_SESSIONS));
  return { kept: sessions.filter(session => keep.has(session)), dropped: sessions.filter(session => !keep.has(session)) };
}

/** Returns false when the browser refused the write (usually its quota). */
function saveSessions(key: string, sessions: ChatSession[]): boolean {
  try {
    localStorage.setItem(key, JSON.stringify(sessions.map(session => ({
      ...session,
      turns: session.turns.slice(-MAX_SAVED_TURNS).map(savedTurn),
    }))));
    return true;
  } catch (error) {
    logError('aiWorkflow.sessions.save', error);
    return false;
  }
}

/** `sessions` with the person's decision on the proposal `key` recorded on its step; the same array when no step takes it. */
function withRunProposalOutcome(sessions: ChatSession[], key: string, outcome: RunProposalOutcome): ChatSession[] {
  const takes = (step: ChatStep) => step.runProposalKey === key && !step.runProposalOutcome;
  const holds = (turn: ChatTurn) => Boolean(turn.steps?.some(takes));
  if (!sessions.some(session => session.turns.some(holds))) return sessions;
  return sessions.map(session => !session.turns.some(holds) ? session : {
    ...session,
    turns: session.turns.map(turn => !holds(turn) ? turn : {
      ...turn,
      steps: turn.steps?.map(step => (takes(step) ? { ...step, runProposalOutcome: outcome } : step)),
    }),
  });
}

/** `sessions` with every decision this page holds for their proposals recorded (a press that ended while the chat was closed). */
function withRunProposalDecisions(sessions: ChatSession[]): ChatSession[] {
  let next = sessions;
  for (const session of sessions) {
    for (const turn of session.turns) {
      for (const step of turn.steps ?? []) {
        const decided = step.runProposalOutcome ? undefined : runProposalDecision(step.runProposalKey);
        if (decided && step.runProposalKey) next = withRunProposalOutcome(next, step.runProposalKey, decided);
      }
    }
  }
  return next;
}

/**
 * Records a decision in the saved copy of a chat that is not on screen, so
 * the card shows it and the next message tells the model, also after a reload.
 */
function saveRunProposalOutcome(storageKey: string, key: string, outcome: RunProposalOutcome): void {
  try {
    const raw = localStorage.getItem(storageKey);
    if (!raw) return;
    const saved = JSON.parse(raw) as ChatSession[];
    const next = withRunProposalOutcome(saved, key, outcome);
    if (next !== saved) localStorage.setItem(storageKey, JSON.stringify(next));
  } catch (error) {
    logError('aiWorkflow.sessions.saveDecision', error);
  }
}

/** Text of a refused request: a plain message, or FastAPI's validation list. */
function apiErrorDetail(body: unknown): string | undefined {
  if (typeof body === 'string') return body;
  if (!body || typeof body !== 'object') return undefined;
  const record = body as Record<string, unknown>;
  const detail = record.error || record.detail || record.message;
  if (typeof detail === 'string') return detail;
  if (Array.isArray(detail)) {
    const messages = detail
      .map(item => (item && typeof item === 'object' ? (item as Record<string, unknown>).msg : undefined))
      .filter((msg): msg is string => typeof msg === 'string' && msg.trim() !== '');
    return messages.length ? messages.join('; ') : undefined;
  }
  return undefined;
}

function loadDrawerWidth(): number {
  try {
    const raw = localStorage.getItem(DRAWER_WIDTH_KEY);
    if (raw) {
      const parsed = Number(raw);
      if (Number.isFinite(parsed)) return parsed;
    }
  } catch { /* ignore */ }
  return AI_DRAWER_DEFAULT_WIDTH;
}

/** What a window this wide leaves the drawer beside the rail and the canvas's minimum width. */
function windowRoom(windowWidth: number): number {
  return windowWidth - RAIL_WIDTH - MIN_CANVAS_WIDTH;
}

/**
 * The workflow a proposal was made for, when that is not the one on screen,
 * with the name its tab has now and whether a tab holds it. A tab whose draft
 * got its cloud row since keeps the proposal under its new id.
 */
function proposalElsewhere(step: ChatStep, shownId: string | undefined, tabs: readonly WorkflowTabRef[] | undefined): (WorkflowTabRef & { open: boolean }) | null {
  const madeFor = step.proposedFor;
  if (!madeFor) return null;
  const id = workflowDocuments.currentId(madeFor.id);
  if (id === shownId) return null;
  const tab = tabs?.find(candidate => candidate.id === id);
  return { id, name: tab?.name || madeFor.name, open: Boolean(tab) };
}

function makeId() {
  return `${Date.now()}_${Math.random().toString(36).slice(2, 9)}`;
}

function appendChatStep(steps: ChatStep[], step: ChatStep): ChatStep[] {
  if (step.type === 'reply_delta') {
    const last = steps[steps.length - 1];
    if (last?.type === 'reply_delta' && (!step.id || !last.id || step.id === last.id)) {
      return [...steps.slice(0, -1), { ...last, content: last.content + step.content }];
    }
  }
  if (step.type === 'reply') {
    return [...steps.filter(previous => previous.type !== 'reply_delta' || (step.id && previous.id && previous.id !== step.id)), step];
  }
  if (step.type === 'commentary' && step.id) {
    return [...steps.filter(previous => previous.type !== 'reply_delta' || previous.id !== step.id), step];
  }
  return [...steps, step];
}

/**
 * What the model is sent of an earlier turn: its text, then one line for each
 * run it proposed that the person started or put off, so the model follows
 * that run instead of proposing it again.
 */
function historyContent(turn: ChatTurn): string {
  const text = turn.content || turn.steps?.filter(step => step.type === 'reply').map(step => step.content).join('\n') || '';
  const notes = runProposalNotes(turn.steps ?? []).join('\n');
  if (!notes) return text.slice(0, MAX_MESSAGE_CHARS);
  return [text.slice(0, Math.max(0, MAX_MESSAGE_CHARS - notes.length - 2)), notes]
    .filter(Boolean).join('\n\n').slice(0, MAX_MESSAGE_CHARS);
}

function toolResultState(step: ChatStep): 'completed' | 'error' | 'cancelled' {
  const inner = step.result?.result;
  if (step.result?.status === 'cancelled' ||
      (inner && typeof inner === 'object' && (inner as Record<string, unknown>).status === 'cancelled')) {
    return 'cancelled';
  }
  return step.status === 'error' ? 'error' : 'completed';
}

function displayToolName(name: string | undefined, fallback: string): string {
  const spaced = (name || fallback).replace(/[_-]+/g, ' ').trim();
  return spaced.charAt(0).toUpperCase() + spaced.slice(1);
}

function createSession(name: string, greeting: string): ChatSession {
  return {
    id: makeId(),
    name,
    turns: [
      {
        id: makeId(),
        role: 'assistant',
        content: greeting,
      },
    ],
    createdAt: Date.now(),
    usedAt: Date.now(),
  };
}

// Module-level skill cache: /ai/skills is fetched at most once per page
// lifetime (the skill list only changes when packs are imported). A failed
// fetch clears the in-flight promise so the next '/' keystroke retries.
let skillsCache: SkillSummary[] | null = null;
let skillsRequest: Promise<SkillSummary[]> | null = null;

function loadSkills(): Promise<SkillSummary[]> {
  if (skillsCache) return Promise.resolve(skillsCache);
  if (!skillsRequest) {
    skillsRequest = apiGet<{ skills?: SkillSummary[] }>('/ai/skills')
      .then(data => {
        skillsCache = Array.isArray(data?.skills) ? data.skills : [];
        return skillsCache;
      })
      .catch(err => {
        skillsRequest = null;
        throw err;
      });
  }
  return skillsRequest;
}

const contextIds = new WeakMap<object, number>();
let nextContextId = 0;
function contextId(context: object): number {
  let id = contextIds.get(context);
  if (id === undefined) { id = ++nextContextId; contextIds.set(context, id); }
  return id;
}

/**
 * Tells the AI button what the assistant's reply is doing: on its way, or
 * arrived while the assistant was out of sight, until it is shown again.
 */
function usePublishedReply(sending: boolean, hidden: boolean): void {
  const setReply = useSetAtom(assistantReplyAtom);
  const [unseen, setUnseen] = useState(false);
  const [wasSending, setWasSending] = useState(sending);
  if (wasSending !== sending) {
    setWasSending(sending);
    if (!sending && hidden) setUnseen(true);
  }
  if (unseen && !hidden) setUnseen(false);
  useEffect(() => { setReply({ running: sending, unseen }); }, [sending, unseen, setReply]);
  useEffect(() => () => setReply(IDLE_ASSISTANT_REPLY), [setReply]);
}

/** A changed owner replaces the whole chat before paint, including attachments. */
export default function AIWorkflowModal(props: AIWorkflowModalProps) {
  const config = useAtomValue(cloudConfigAtom);
  const invite = useAtomValue(cloudInviteSessionAtom);
  const mcpRuntime = getMcpRuntime();
  const guestInvite = invite && !invite.member;
  const privacyScope = resolveBrowserStorageScope(config, Boolean(guestInvite));
  const storageKey = mcpRuntime ? null : browserStorageKey(STORAGE_KEY, privacyScope);
  let scope = privacyScope.identity;
  const invitationContext = guestInvite ? `${contextId(invite)}:${invite.workflowId}:${props.workflow.id || ''}` : 'member';
  if (mcpRuntime) scope = `mcp:${contextId(mcpRuntime)}:${scope}:${invitationContext}`;
  else if (guestInvite) scope = `invite:${invitationContext}:${scope}`;
  return <AIWorkflowSession key={storageKey || scope} {...props} storageKey={storageKey} mcpRuntime={mcpRuntime} />;
}

function AIWorkflowSession({
  workflow, workflowTabs, onShowWorkflow, onClose, onApplyWorkflow, onRetryRun, storageKey, mcpRuntime, presentationHidden = false,
  drawerRef, maxDrawerWidth,
}: AIWorkflowModalProps & {
  storageKey: string | null;
  mcpRuntime: ReturnType<typeof getMcpRuntime>;
}) {
  const { t } = useTranslation();
  const [sessions, setSessions] = useState<ChatSession[]>(() => {
    if (mcpRuntime) return [createSession('Host AI', 'Send a prompt to your MCP host. Replies appear in the host chat.')];
    const saved = withRunProposalDecisions(loadSessions(storageKey, t('aiWorkflow.generation.interrupted')));
    return saved.length > 0 ? saved : [createSession(t('aiWorkflow.defaultSessionName'), t('aiWorkflow.greeting'))];
  });
  const [activeSessionId, setActiveSessionId] = useState<string>(sessions[0]?.id || '');
  const [showMenu, setShowMenu] = useState(false);
  const [input, setInput] = useState('');
  const [sending, setSending] = useState(false);
  const [now, setNow] = useState(Date.now());
  const [attachments, setAttachments] = useState<AttachedFile[]>([]);
  const [renamingId, setRenamingId] = useState<string | null>(null);
  const [renameValue, setRenameValue] = useState('');
  // Pop-out mode: same chat state, larger centered window with a session
  // sidebar. `false` is the classic right-hand drawer.
  const [isPoppedOut, setIsPoppedOut] = useState(false);
  // Resizable drawer width (drawer mode only; persisted). What shows is that
  // width as far as the editor's layout has room for it beside the canvas.
  const [drawerWidth, setDrawerWidth] = useState(() => {
    const windowWidth = typeof window === 'undefined' ? 1024 : window.innerWidth;
    return clampDrawerWidth(loadDrawerWidth(), windowWidth, windowRoom(windowWidth));
  });
  const [isResizing, setIsResizing] = useState(false);
  const [viewportWidth, setViewportWidth] = useState(() =>
    typeof window === 'undefined' ? 1024 : window.innerWidth
  );
  const shownWidth = clampDrawerWidth(drawerWidth, viewportWidth, maxDrawerWidth);
  const maxDrawerWidthRef = useRef(maxDrawerWidth);
  useLayoutEffect(() => { maxDrawerWidthRef.current = maxDrawerWidth; }, [maxDrawerWidth]);
  // Slash-command skill autocomplete. skillQuery === null means the dropdown
  // is closed; otherwise it is the text after the leading '/'.
  const [availableSkills, setAvailableSkills] = useState<SkillSummary[]>(skillsCache || []);
  const [skillQuery, setSkillQuery] = useState<string | null>(null);
  const [skillIndex, setSkillIndex] = useState(0);
  const bottomRef = useRef<HTMLDivElement>(null);
  const fileInputRef = useRef<HTMLInputElement>(null);
  const sessionsButtonRef = useRef<HTMLButtonElement>(null);
  const resizeDragRef = useRef<{ startX: number; startWidth: number } | null>(null);
  // AbortController for the in-flight chat fetch — lets the user Stop a slow
  // tool-using turn instead of being forced to wait for it to finish.
  const inFlightRef = useRef<AbortController | null>(null);
  const requestIdRef = useRef(0);
  const mountedRef = useRef(true);
  const activeSessionIdRef = useRef(activeSessionId);
  const invalidateRequest = useCallback(() => {
    requestIdRef.current++;
    inFlightRef.current?.abort();
  }, []);

  useEffect(() => { activeSessionIdRef.current = activeSessionId; }, [activeSessionId]);
  useEffect(() => {
    if (!sending) return;
    const timer = window.setInterval(() => setNow(Date.now()), 1000);
    return () => window.clearInterval(timer);
  }, [sending]);
  useLayoutEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
      invalidateRequest();
    };
  }, [invalidateRequest]);

  const activeSession = sessions.find(s => s.id === activeSessionId) || sessions[0];
  const turns = activeSession?.turns || [];

  const skillMatches = skillQuery !== null ? filterSkills(skillQuery, availableSkills) : [];
  const skillDropdownVisible = skillQuery !== null && skillMatches.length > 0;

  // Out of sight the chat is not scrolled: the drawer is not where it shows,
  // and the latest turn is brought into view when it is shown again.
  useEffect(() => {
    if (!presentationHidden) bottomRef.current?.scrollIntoView({ behavior: 'smooth' });
  }, [turns, sending, presentationHidden]);
  usePublishedReply(sending, presentationHidden);
  // The session menu does not wait behind another occupant to open by itself later.
  if (presentationHidden && showMenu) setShowMenu(false);

  // At most one write per SAVE_INTERVAL_MS, of the latest sessions, and still
  // while a reply streams: a turn saved mid-stream is what loadSessions marks
  // as interrupted after a crash or reload. Pending changes are written when
  // the page is hidden or this session unmounts, always to the key it was
  // mounted with, so another account's key is never written.
  const latestSessionsRef = useRef(sessions);
  const saveTimerRef = useRef<number | null>(null);
  const unsavedRef = useRef(false);
  const quotaReportedRef = useRef(false);
  const droppedReportedRef = useRef(new Set<string>());
  const flushSessions = useCallback(() => {
    if (saveTimerRef.current !== null) window.clearTimeout(saveTimerRef.current);
    saveTimerRef.current = null;
    if (!storageKey || !unsavedRef.current) return;
    unsavedRef.current = false;
    const { kept, dropped } = sessionsToKeep(latestSessionsRef.current, activeSessionIdRef.current);
    // Each session is reported once when it stops being saved, and again if
    // it is opened, saved again and later dropped once more.
    const newlyDropped = dropped.filter(session => !droppedReportedRef.current.has(session.id));
    droppedReportedRef.current = new Set(dropped.map(session => session.id));
    if (newlyDropped.length > 0) {
      toast.info(t('aiWorkflow.storage.sessionsDroppedTitle'), {
        message: t('aiWorkflow.storage.sessionsDroppedMessage', {
          count: newlyDropped.length, max: MAX_SAVED_SESSIONS, names: newlyDropped.map(session => session.name).join(', '),
        }),
      });
    }
    if (saveSessions(storageKey, kept) || quotaReportedRef.current) return;
    quotaReportedRef.current = true;
    toast.warning(t('aiWorkflow.storage.saveFailedTitle'), { message: t('aiWorkflow.storage.saveFailedMessage') });
  }, [storageKey, t]);
  useEffect(() => {
    latestSessionsRef.current = sessions;
    if (!storageKey) return;
    unsavedRef.current = true;
    if (saveTimerRef.current === null) saveTimerRef.current = window.setTimeout(flushSessions, SAVE_INTERVAL_MS);
  }, [sessions, storageKey, flushSessions]);
  useEffect(() => {
    window.addEventListener('pagehide', flushSessions);
    return () => {
      window.removeEventListener('pagehide', flushSessions);
      flushSessions();
    };
  }, [flushSessions]);
  // A decision on a proposal is kept with the step that carries it, so the
  // card stays decided after a reload and the next message tells the model
  // what the person did, whichever card or chat was on screen at the time.
  useRunProposals();
  useEffect(() => holdRunProposalDecisions((key, outcome) => {
    setSessions(prev => withRunProposalOutcome(prev, key, outcome));
    return withRunProposalOutcome(latestSessionsRef.current, key, outcome) !== latestSessionsRef.current;
  }), []);

  // Persist the drawer width (clamped value, so a tiny viewport never stores a
  // width that would be off-screen on a larger display).
  useEffect(() => {
    try {
      localStorage.setItem(DRAWER_WIDTH_KEY, String(drawerWidth));
    } catch { /* ignore */ }
  }, [drawerWidth]);

  // Track the viewport so the inline drawer width can be suppressed when the
  // CSS media query takes over (mobile full-width drawer). A narrower window
  // also narrows the stored width to what it leaves beside the canvas.
  useEffect(() => {
    function handleResize() {
      setViewportWidth(window.innerWidth);
      setDrawerWidth(width => clampDrawerWidth(width, window.innerWidth, windowRoom(window.innerWidth)));
    }
    window.addEventListener('resize', handleResize);
    return () => window.removeEventListener('resize', handleResize);
  }, []);

  // Keep the highlighted skill inside the visible match list.
  useEffect(() => {
    setSkillIndex(i => Math.min(i, Math.max(skillMatches.length - 1, 0)));
  }, [skillMatches.length]);

  const interruptCurrentTurn = useCallback(() => {
    inFlightRef.current?.abort();
    requestIdRef.current++;
    setSending(false);
    const sessionId = activeSessionIdRef.current;
    setSessions(prev => prev.map(session => session.id === sessionId ? {
      ...session,
      turns: session.turns.map(turn => turn.streaming ? {
        ...turn,
        streaming: false,
        steps: [...(turn.steps || []), { type: 'status', content: t('aiWorkflow.generation.stopped') } as ChatStep],
      } : turn),
    } : session));
  }, [t]);

  const createNewSession = useCallback(() => {
    if (inFlightRef.current) interruptCurrentTurn();
    const s = createSession(t('aiWorkflow.defaultSessionName'), t('aiWorkflow.greeting'));
    setSessions(prev => [s, ...prev]);
    setActiveSessionId(s.id);
    setShowMenu(false);
  }, [t, interruptCurrentTurn]);

  const switchSession = useCallback((id: string) => {
    if (id !== activeSessionIdRef.current) {
      if (inFlightRef.current) interruptCurrentTurn();
      const usedAt = Date.now();
      setSessions(prev => prev.map(session => (session.id === id ? { ...session, usedAt } : session)));
    }
    setActiveSessionId(id);
    setShowMenu(false);
  }, [interruptCurrentTurn]);

  const deleteSession = useCallback((id: string, e: React.MouseEvent) => {
    e.stopPropagation();
    if (id === activeSessionIdRef.current) {
      if (inFlightRef.current) interruptCurrentTurn();
    }
    const replacement = createSession(t('aiWorkflow.defaultSessionName'), t('aiWorkflow.greeting'));
    // The sessions updater runs first (its state is declared first), so the
    // active-id updater sees the list this deletion produced.
    let remaining: ChatSession[] = [];
    setSessions(prev => {
      const next = prev.filter(s => s.id !== id);
      if (next.length === 0) next.push(replacement);
      remaining = next;
      return next;
    });
    setActiveSessionId(prev => (prev === id ? remaining[0]?.id || replacement.id : prev));
  }, [t, interruptCurrentTurn]);

  const startRename = useCallback((s: ChatSession, e: React.MouseEvent) => {
    e.stopPropagation();
    setRenamingId(s.id);
    setRenameValue(s.name);
  }, []);

  // From the drawer's session menu the new name is asked for in a dialog: a
  // field inside a menu would lose Escape, Home and End to the menu.
  const renameFromMenu = useCallback(async (s: ChatSession) => {
    setShowMenu(false);
    const name = (await promptDialog({
      title: t('common.rename'),
      message: t('aiWorkflow.sessions.renamePrompt'),
      defaultValue: s.name,
      confirmLabel: t('common.rename'),
    }))?.trim();
    if (name) setSessions(prev => prev.map(session => (session.id === s.id ? { ...session, name } : session)));
  }, [t]);

  const commitRename = useCallback(() => {
    if (!renamingId || !renameValue.trim()) {
      setRenamingId(null);
      return;
    }
    setSessions(prev =>
      prev.map(s => (s.id === renamingId ? { ...s, name: renameValue.trim() } : s))
    );
    setRenamingId(null);
  }, [renamingId, renameValue]);

  const readFileAsAttachment = useCallback(async (file: File): Promise<AttachedFile | null> => {
    if (file.size > MAX_FILE_SIZE) return null;
    const content = await new Promise<string>(resolve => {
      const reader = new FileReader();
      reader.onloadend = () => resolve(reader.result as string);
      reader.readAsDataURL(file);
    });
    return {
      name: file.name,
      mime_type: file.type || 'application/octet-stream',
      content,
    };
  }, []);

  const addAttachments = useCallback((added: AttachedFile[]) => {
    if (added.length === 0) return;
    if (attachments.length + added.length > MAX_ATTACHMENTS) {
      toast.warning(t('aiWorkflow.input.tooManyFiles', { count: MAX_ATTACHMENTS }));
    }
    setAttachments(prev => [...prev, ...added].slice(0, MAX_ATTACHMENTS));
  }, [attachments.length, t]);

  const handleFileSelect = useCallback(async (e: React.ChangeEvent<HTMLInputElement>) => {
    const files = e.target.files;
    if (!files) return;
    const newAttachments: AttachedFile[] = [];
    for (const file of Array.from(files)) {
      const att = await readFileAsAttachment(file);
      if (att) newAttachments.push(att);
    }
    addAttachments(newAttachments);
    if (fileInputRef.current) fileInputRef.current.value = '';
  }, [readFileAsAttachment, addAttachments]);

  const handlePaste = useCallback(async (e: React.ClipboardEvent<HTMLInputElement>) => {
    const items = e.clipboardData.items;
    const text = e.clipboardData.getData('text');

    // Check for pasted canvas nodes (bionodulo_clipboard:...)
    if (text && text.startsWith('bionodulo_clipboard:')) {
      e.preventDefault();
      try {
        const payload = JSON.parse(text.slice('bionodulo_clipboard:'.length));
        const nodeCount = payload.nodes?.length || 0;
        const edgeCount = payload.edges?.length || 0;
        const nodeNames = payload.nodes?.map((n: any) => n.type || n.id).join(', ') || '';
        const blob = new Blob([JSON.stringify(payload, null, 2)], { type: 'application/json' });
        const file = new File([blob], `selected_nodes_${nodeCount}.json`, { type: 'application/json' });
        const att = await readFileAsAttachment(file);
        if (att) {
          addAttachments([att]);
          if (!input.trim()) {
            const nodeLabel = t('aiWorkflow.input.pastedNodes.nodeLabel', { count: nodeCount });
            const edgeSuffix = edgeCount > 0
              ? t('aiWorkflow.input.pastedNodes.edgeSuffix', {
                  edgeLabel: t('aiWorkflow.input.pastedNodes.edgeLabel', { count: edgeCount }),
                })
              : '';
            setInput(t('aiWorkflow.input.pastedNodes.prompt', { nodeLabel, edgeSuffix, nodeNames }));
          }
        }
      } catch { /* ignore malformed clipboard */ }
      return;
    }

    // Check for pasted image files
    if (items) {
      const imageFiles: File[] = [];
      for (const item of Array.from(items)) {
        if (item.kind === 'file' && item.type.startsWith('image/')) {
          const file = item.getAsFile();
          if (file) imageFiles.push(file);
        }
      }
      if (imageFiles.length > 0) {
        e.preventDefault();
        const newAttachments: AttachedFile[] = [];
        for (const file of imageFiles) {
          const att = await readFileAsAttachment(file);
          if (att) newAttachments.push(att);
        }
        addAttachments(newAttachments);
      }
    }
  }, [readFileAsAttachment, addAttachments, input, t]);

  const removeAttachment = useCallback((index: number) => {
    setAttachments(prev => prev.filter((_, i) => i !== index));
  }, []);

  const sendChat = useCallback(async (
    userMsg: string,
    currentAttachments: AttachedFile[],
    historyOverride?: ChatTurn[],
    notice?: string,
  ) => {
    const historyTurns = historyOverride ?? turns;
    const sessionId = activeSessionId;
    const requestId = ++requestIdRef.current;
    const abortController = new AbortController();
    inFlightRef.current = abortController;
    setSending(true);
    const startedAt = Date.now();
    setNow(startedAt);
    const initialSteps: ChatStep[] = notice ? [{ type: 'status', content: notice, status: 'completed' }] : [];
    setSessions(prev => prev.map(s => s.id === sessionId
      ? { ...s, usedAt: startedAt, turns: [...s.turns, { id: makeId(), role: 'assistant', steps: initialSteps, streaming: true, startedAt, lastActivityAt: startedAt }] }
      : s));

    const updateTurn = (update: (turn: ChatTurn) => ChatTurn) => {
      if (requestIdRef.current !== requestId) return;
      setSessions(prev => prev.map(s => {
        if (s.id !== sessionId) return s;
        const turns = [...s.turns];
        const last = turns.length - 1;
        if (last < 0 || turns[last].role !== 'assistant' || !turns[last].streaming) return s;
        turns[last] = update(turns[last]);
        return { ...s, turns };
      }));
    };

    // What a proposal of this reply is made from. The catalogue entries of the nodes are no part of what is compared.
    const madeFrom: RoomContent = {
      name: workflow.name || t('common.untitled'),
      nodes: workflow.nodes.map(({ node_info: _info, ...node }) => node),
      edges: workflow.edges,
      parameters: workflow.parameters,
      comments: workflow.comments,
    };
    const history = historyTurns.map(turn => ({ role: turn.role, content: historyContent(turn) }));
    try {
      if (mcpRuntime) {
        updateTurn(turn => ({
          ...turn,
          steps: [{ type: 'status', content: 'Sending to host AI…', status: 'running' }],
        }));
        await mcpRuntime.sendMessage(userMsg, workflow);
        updateTurn(turn => ({
          ...turn,
          streaming: false,
          steps: [{ type: 'status', content: 'Sent to host AI. Continue in the host chat.', status: 'completed' }],
        }));
        return;
      }
      let terminalError = false;
      await streamAIChat({
        message: userMsg,
        workflow,
        workflow_id: workflow.id || null,
        history,
        files: currentAttachments,
      }, event => {
        if (event.type === 'error') terminalError = true;
        claimAssistantRun(event, workflow.name);
        const proposedRun = runProposalOf(event);
        const runProposalKey = proposedRun ? makeId() : undefined;
        // A proposed run is made for the workflow this message was sent with,
        // as it was sent; a re-run for the workflow of the run it starts again.
        if (proposedRun && runProposalKey) {
          markRunProposalLive(runProposalKey, workflow, {
            target: (proposedRun.action === 'run' ? workflow.id : proposedRun.workflowId) || null,
            save: storageKey ? outcome => saveRunProposalOutcome(storageKey, runProposalKey, outcome) : undefined,
          });
        }
        const madeForThisWorkflow = Boolean(event.workflow) || proposedRun?.action === 'run';
        const step: ChatStep = {
          ...event,
          workflow: event.workflow
            ? sanitizeWorkflow(event.workflow, workflow, t('common.untitled'))
            : undefined,
          ...(event.workflow ? { madeFrom } : {}),
          ...(madeForThisWorkflow && workflow.id ? { proposedFor: { id: workflow.id, name: workflow.name || t('common.untitled') } } : {}),
          ...(runProposalKey ? { runProposalKey } : {}),
        };
        updateTurn(turn => ({
          ...turn,
          steps: appendChatStep(turn.steps || [], step),
          lastActivityAt: Date.now(),
        }));
      }, abortController.signal);
      updateTurn(turn => ({ ...turn, streaming: false, isError: terminalError }));
    } catch (err) {
      if (requestIdRef.current !== requestId) return;
      const stopped = abortController.signal.aborted || (err instanceof DOMException && err.name === 'AbortError');
      if (!stopped) logError('aiWorkflow.chat', err);
      let message = stopped ? t('aiWorkflow.generation.stopped') : err instanceof Error ? err.message : String(err);
      if (err instanceof ApiError) {
        const detail = apiErrorDetail(err.body);
        message = typeof detail === 'string' && detail.trim() ? detail.slice(0, 500)
          : err.status === 401 ? t('aiWorkflow.error.signIn')
            : err.status === 429 ? t('aiWorkflow.error.quota') : message;
      }
      updateTurn(turn => ({
        ...turn,
        streaming: false,
        isError: !stopped,
        steps: turn.steps?.some(step => step.type === 'error')
          ? turn.steps
          : [...(turn.steps || []), { type: stopped ? 'status' : 'error', content: message, status: stopped ? 'completed' : 'error' }],
      }));
    } finally {
      if (requestIdRef.current === requestId) {
        inFlightRef.current = null;
        setSending(false);
      }
    }
  }, [activeSessionId, turns, workflow, t, mcpRuntime, storageKey]);

  const send = useCallback(async () => {
    if ((!input.trim() && (!attachments.length || mcpRuntime)) || sending) return;
    const userMsg = input.trim();
    if (userMsg.length > MAX_MESSAGE_CHARS) {
      toast.error(t('aiWorkflow.input.messageTooLong', { limit: MAX_MESSAGE_CHARS.toLocaleString() }));
      return;
    }
    setInput('');
    setSkillQuery(null);
    const currentAttachments = attachments;
    setAttachments([]);

    const userTurn: ChatTurn = {
      id: makeId(),
      role: 'user',
      content: userMsg,
      files: currentAttachments.length > 0 ? currentAttachments : undefined,
    };

    setSessions(prev =>
      prev.map(s =>
        s.id === activeSessionId ? { ...s, turns: [...s.turns, userTurn] } : s
      )
    );

    await sendChat(userMsg, currentAttachments);
  }, [input, attachments, sending, activeSessionId, sendChat, mcpRuntime, t]);

  const stop = useCallback(() => {
    inFlightRef.current?.abort();
  }, []);

  // Regenerate strips the last assistant turn, then re-sends the previous
  // user turn. Useful when the model picked a bad tool path or produced a
  // weak answer and the user wants another shot without retyping.
  const regenerate = useCallback(async () => {
    if (sending) return;
    const lastUserIdx = [...turns].reverse().findIndex(t => t.role === 'user');
    if (lastUserIdx < 0) return;
    const realIdx = turns.length - 1 - lastUserIdx;
    const lastUserTurn = turns[realIdx];
    const userMsg = lastUserTurn.content || '';
    // Only names are kept across a reload, and the backend needs the bytes.
    const files = lastUserTurn.files || [];
    const currentAttachments = files.filter(hasContent);
    const dropped = files.filter(file => !hasContent(file)).map(file => file.name);
    const notice = dropped.length
      ? t('aiWorkflow.generation.attachmentsNotResent', { names: dropped.join(', ') })
      : undefined;
    // Keep everything up to AND including the last user turn; drop assistant
    // turns that came after it (there should be exactly one).
    const truncated = turns.slice(0, realIdx + 1);
    setSessions(prev =>
      prev.map(s => (s.id === activeSessionId ? { ...s, turns: truncated } : s))
    );
    await sendChat(userMsg, currentAttachments, turns.slice(0, realIdx), notice);
  }, [sending, turns, activeSessionId, sendChat, t]);

  const insertQuickPrompt = useCallback((prompt: string) => {
    setInput(prompt);
  }, []);

  const applyingRef = useRef(false);
  const handleApply = useCallback(
    async (step: ChatStep) => {
      if (!mountedRef.current || sending || inFlightRef.current || !step.workflow || applyingRef.current) return;
      // Asked again at the press: a proposal only ever goes into the workflow it was made for.
      if (proposalElsewhere(step, workflow.id, undefined)) return;
      // In a shared session the person may be asked first. One press, one question.
      applyingRef.current = true;
      let applied: boolean | void;
      try {
        applied = await onApplyWorkflow(step.workflow, step.madeFrom);
      } finally {
        applyingRef.current = false;
      }
      if (applied === false || !mountedRef.current) return;
      setSessions(prev =>
        prev.map(s =>
          s.id === activeSessionId
            ? {
                ...s,
                turns: [
                  ...s.turns,
                  { id: makeId(), role: 'assistant', content: t('aiWorkflow.steps.applySuccess') },
                ],
              }
            : s
        )
      );
    },
    [onApplyWorkflow, activeSessionId, sending, t, workflow.id]
  );

  /** The card of a run the assistant proposed, for the workflow on screen now. */
  const renderRunProposal = (step: ChatStep, proposal: RunProposal, key: number) => {
    const elsewhere = proposal.action === 'run' ? proposalElsewhere(step, workflow.id, workflowTabs) : null;
    const nodesOnScreen = proposal.action === 'run'
      ? !elsewhere
      : Boolean(proposal.workflowId && workflow.id && workflowDocuments.currentId(proposal.workflowId) === workflow.id);
    return (
      <RunProposalCard
        key={key}
        proposal={proposal}
        proposalKey={step.runProposalKey}
        outcome={step.runProposalOutcome}
        workflow={workflow}
        elsewhere={elsewhere}
        nodesOnScreen={nodesOnScreen}
        onShowWorkflow={onShowWorkflow}
        onRetryRun={onRetryRun}
      />
    );
  };

  // --- Slash-command skill autocomplete -----------------------------------

  const handleInputChange = useCallback((value: string) => {
    setInput(value);
    if (mcpRuntime) return;
    if (value.startsWith('/')) {
      setSkillQuery(value.slice(1));
      setSkillIndex(0);
      if (!skillsCache) {
        // Best-effort: the dropdown simply stays empty when the fetch fails.
        loadSkills().then(setAvailableSkills).catch(() => { /* autocomplete unavailable */ });
      }
    } else if (skillQuery !== null) {
      setSkillQuery(null);
    }
  }, [skillQuery, mcpRuntime]);

  const selectSkill = useCallback((skill: SkillSummary) => {
    setInput(`/${skill.name} `);
    setSkillQuery(null);
  }, []);

  const handleInputKeyDown = useCallback((e: React.KeyboardEvent<HTMLInputElement>) => {
    if (e.nativeEvent.isComposing) return;
    if (skillQuery !== null) {
      if (e.key === 'Escape') {
        e.preventDefault();
        e.stopPropagation();
        setSkillQuery(null);
        return;
      }
      if (skillDropdownVisible) {
        if (e.key === 'ArrowDown') {
          e.preventDefault();
          setSkillIndex(i => Math.min(i + 1, skillMatches.length - 1));
          return;
        }
        if (e.key === 'ArrowUp') {
          e.preventDefault();
          setSkillIndex(i => Math.max(i - 1, 0));
          return;
        }
        if (e.key === 'Tab' || e.key === 'Enter') {
          e.preventDefault();
          const skill = skillMatches[Math.min(skillIndex, skillMatches.length - 1)];
          if (skill) selectSkill(skill);
          return;
        }
      }
    }
    if (e.key === 'Enter') send();
  }, [skillQuery, skillDropdownVisible, skillMatches, skillIndex, selectSkill, send]);

  // --- Drawer resize --------------------------------------------------------

  const startResize = useCallback((e: React.MouseEvent) => {
    e.preventDefault();
    resizeDragRef.current = { startX: e.clientX, startWidth: shownWidth };
    setIsResizing(true);
    document.body.style.userSelect = 'none';
    const handleMove = (ev: MouseEvent) => {
      const drag = resizeDragRef.current;
      if (!drag) return;
      // The handle sits on the LEFT edge: dragging left grows the drawer, up
      // to where the canvas would get less than its minimum.
      setDrawerWidth(clampDrawerWidth(drag.startWidth + (drag.startX - ev.clientX), window.innerWidth, maxDrawerWidthRef.current));
    };
    const handleUp = () => {
      resizeDragRef.current = null;
      setIsResizing(false);
      document.body.style.userSelect = '';
      window.removeEventListener('mousemove', handleMove);
      window.removeEventListener('mouseup', handleUp);
    };
    window.addEventListener('mousemove', handleMove);
    window.addEventListener('mouseup', handleUp);
  }, [shownWidth]);

  // --- Shared JSX (drawer + pop-out render the same chat, same state) ------

  // The popped-out window lists the sessions beside the chat, renamed in place.
  const sessionItems = sessions.map(s => (
    <div
      key={s.id}
      className={`ai-session-item ${s.id === activeSessionId ? 'active' : ''}`}
      onClick={() => switchSession(s.id)}
    >
      {renamingId === s.id ? (
        <input
          className="text-input text-input-sm"
          value={renameValue}
          onChange={e => setRenameValue(e.target.value)}
          onKeyDown={e => {
            if (e.key === 'Enter') commitRename();
            if (e.key === 'Escape') {
              // Cancels the rename only: the popped-out window stays open.
              e.preventDefault();
              setRenamingId(null);
            }
          }}
          onBlur={commitRename}
          autoFocus
          onClick={e => e.stopPropagation()}
        />
      ) : (
        <>
          <span className="ai-session-name">{s.name}</span>
          <span className="ai-session-meta">{t('aiWorkflow.sessions.messageCount', { count: s.turns.length })}</span>
        </>
      )}
      {renamingId !== s.id && (
        <div className="ai-session-actions">
          <button
            className="btn btn-icon btn-xs"
            title={t('common.rename')}
            onClick={e => startRename(s, e)}
          >
            <Icon name="edit" size={10} />
          </button>
          <button
            className="btn btn-icon btn-xs"
            title={t('common.delete')}
            onClick={e => deleteSession(s.id, e)}
          >
            <Icon name="trash" size={10} />
          </button>
        </div>
      )}
    </div>
  ));

  // The drawer's session menu: New, then a row per session whose buttons
  // (open, rename, delete) are reached with the arrow keys like any menu row.
  const sessionMenuItems: MenuItem[] = [
    {
      key: 'header',
      kind: 'custom',
      render: () => (
        <div className="ai-session-menu-header">
          <strong>{t('aiWorkflow.sessions.menuTitle')}</strong>
          <button className="btn btn-primary btn-sm" onClick={createNewSession}>
            <Icon name="plus" size={12} /> {t('aiWorkflow.sessions.newSession')}
          </button>
        </div>
      ),
    },
    ...sessions.map((s): MenuItem => ({
      key: s.id,
      kind: 'custom',
      render: () => (
        <div className={`ai-session-item ${s.id === activeSessionId ? 'active' : ''}`}>
          <button
            type="button"
            className="ai-session-open"
            role="menuitemradio"
            aria-checked={s.id === activeSessionId}
            onClick={() => switchSession(s.id)}
          >
            <span className="ai-session-name">{s.name}</span>
            <span className="ai-session-meta">{t('aiWorkflow.sessions.messageCount', { count: s.turns.length })}</span>
          </button>
          <div className="ai-session-actions">
            <button className="btn btn-icon btn-xs" title={t('common.rename')} onClick={() => { void renameFromMenu(s); }}>
              <Icon name="edit" size={10} />
            </button>
            <button className="btn btn-icon btn-xs" title={t('common.delete')} onClick={e => deleteSession(s.id, e)}>
              <Icon name="trash" size={10} />
            </button>
          </div>
        </div>
      ),
    })),
  ];

  const renderHeader = (inPopout: boolean) => (
    <div className="ai-drawer-header">
      <span style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
        {!inPopout && !mcpRuntime && (
          <button
            ref={sessionsButtonRef}
            className="btn btn-icon btn-sm"
            onClick={() => setShowMenu(!showMenu)}
            title={t('aiWorkflow.sessions.openTitle')}
            aria-haspopup="menu"
            aria-expanded={showMenu}
          >
            <Icon name="menu" size={16} />
          </button>
        )}
        <Icon name="wand" size={16} /> {t('aiWorkflow.title')}
      </span>
      <span style={{ display: 'flex', alignItems: 'center', gap: 4 }}>
        <button
          className="btn btn-icon btn-sm"
          onClick={() => setIsPoppedOut(!inPopout)}
          title={inPopout ? t('aiWorkflow.popout.dockTitle') : t('aiWorkflow.popout.openTitle')}
        >
          <Icon name={inPopout ? 'minimize' : 'maximize'} size={14} />
        </button>
        <button className="btn btn-icon btn-sm" onClick={onClose} title={t('common.close')}>
          <Icon name="close" size={14} />
        </button>
      </span>
    </div>
  );

  const chatBody = (
    <div className="ai-drawer-body">
      <div className="ai-chat-scroll">
        {turns.map(turn => (
          <div key={turn.id} className={`ai-turn ${turn.role}`}>
            {turn.role === 'user' ? (
              <div className="ai-msg user">
                {turn.content}
                {turn.files && turn.files.length > 0 && (
                  <div className="ai-file-chips">
                    {turn.files.map((f, fi) => (
                      <span key={fi} className="ai-file-chip">
                        <Icon name="file" size={10} /> {f.name}
                      </span>
                    ))}
                  </div>
                )}
              </div>
            ) : (
              <div className={`ai-msg assistant ${turn.isError ? 'ai-error' : ''}`}>
                {turn.isError && !turn.steps?.length ? (
                  <>
                    <Icon name="warning" size={14} className="ai-error-icon" />
                    <div className="ai-error-text">
                      <div>{t('aiWorkflow.error.backend', { message: turn.content || '' })}</div>
                      <div className="ai-error-hint">{t('aiWorkflow.error.hint')}</div>
                    </div>
                  </>
                ) : turn.steps ? (
                  <div className="ai-steps">
                    {turn.streaming && (
                      <div className="ai-activity-summary" role="status">
                        <span className="ai-spinner" />
                        <span>{turn.steps.length ? t('aiWorkflow.generation.active') : t('aiWorkflow.generation.queued')}</span>
                        <span>{t('aiWorkflow.generation.elapsed', { seconds: Math.max(0, Math.floor((now - (turn.startedAt || now)) / 1000)) })}</span>
                        <span>{t('aiWorkflow.generation.lastActivity', { seconds: Math.max(0, Math.floor((now - (turn.lastActivityAt || now)) / 1000)) })}</span>
                        {!mcpRuntime && <button className="btn btn-sm btn-ghost" onClick={stop} title={t('aiWorkflow.generation.stopTitle')}>
                          {t('aiWorkflow.generation.stop')}
                        </button>}
                      </div>
                    )}
                    {turn.steps.map((step, si) => {
                      const proposedRun = runProposalOf(step);
                      if (proposedRun) return renderRunProposal(step, proposedRun, si);
                      return <StepRenderer
                        key={si}
                        step={step}
                        onApply={handleApply}
                        applyDisabled={sending}
                        elsewhere={step.type === 'propose_changes' ? proposalElsewhere(step, workflow.id, workflowTabs) : null}
                        onShowWorkflow={onShowWorkflow}
                        statusOutcome={step.type === 'status' && step.status === 'running'
                          ? (() => {
                              const later = turn.steps?.slice(si + 1) || [];
                              if (later.some(next => ['commentary', 'tool_call', 'reply', 'propose_changes'].includes(next.type))) return 'received';
                              if (later.some(next => next.type === 'error')) return 'error';
                              return turn.streaming ? undefined : 'ended';
                            })()
                          : undefined}
                        toolOutcome={step.type === 'tool_call'
                          ? (() => {
                              const result = turn.steps?.find(later => later.type === 'tool_result' && later.id && later.id === step.id);
                              if (!result) return undefined;
                              // A run the assistant only proposed has not run: the row says where the person's decision stands.
                              return runProposalOf(result)
                                ? { proposal: runProposalState(result.runProposalKey, result.runProposalOutcome) }
                                : toolResultState(result);
                            })()
                          : undefined}
                      />;
                    })}
                    {!turn.streaming && !turn.isError && turn.model && <div className="ai-model-badge">{turn.model}</div>}
                  </div>
                ) : (
                  <div
                    className="ai-markdown"
                    dangerouslySetInnerHTML={{ __html: renderMarkdownToHtml(turn.content || '') }}
                  />
                )}
              </div>
            )}
          </div>
        ))}
        <div ref={bottomRef} />
      </div>
    </div>
  );

  const chatFooter = (
    <div className="ai-drawer-footer">
      {/* Quick prompt chips: only show when the conversation is empty (one
          primer assistant turn) and we're not mid-send. They let the user
          kick off a useful tool-using turn with one click. */}
      {!mcpRuntime && turns.length <= 1 && !sending && (
        <div className="ai-quick-prompts">
          {QUICK_PROMPTS.map(qp => (
            <button
              key={qp.id}
              className="ai-quick-prompt"
              onClick={() => insertQuickPrompt(t(qp.promptKey))}
              title={t(qp.promptKey)}
            >
              {t(qp.labelKey)}
            </button>
          ))}
        </div>
      )}
      {/* Regenerate is offered after any assistant turn so the user can
          quickly retry without retyping the question. */}
      {!mcpRuntime && !sending && turns.length > 1 && turns[turns.length - 1].role === 'assistant' && (
        <div className="ai-quick-prompts">
          <button className="ai-quick-prompt" onClick={regenerate} title={t('aiWorkflow.generation.regenerateTitle')}>
            ↻ {t(turns[turns.length - 1].isError ? 'aiWorkflow.generation.retry' : 'aiWorkflow.generation.regenerate')}
          </button>
        </div>
      )}
      {attachments.length > 0 && (
        <div className="ai-attachments-row">
          {attachments.map((f, i) => (
            <span key={i} className="ai-attachment-chip">
              <Icon name="file" size={10} /> {f.name}
              <button className="ai-attachment-remove" onClick={() => removeAttachment(i)}>
                <Icon name="close" size={8} />
              </button>
            </span>
          ))}
        </div>
      )}
      {skillDropdownVisible && (
        <div className="ai-skill-dropdown nodrag" role="listbox" aria-label={t('aiWorkflow.skills.listLabel')}>
          {skillMatches.map((skill, i) => (
            <button
              key={skill.name}
              type="button"
              role="option"
              aria-selected={i === skillIndex}
              className={`ai-skill-option ${i === skillIndex ? 'active' : ''}`}
              onMouseDown={e => e.preventDefault()}
              onClick={() => selectSkill(skill)}
              onMouseEnter={() => setSkillIndex(i)}
            >
              <span className="ai-skill-name">/{skill.name}</span>
              <span className="ai-skill-desc">{skill.description}</span>
            </button>
          ))}
        </div>
      )}
      {/* In an MCP host the host's own AI answers. */}
      {!mcpRuntime && <AssistantDataNote />}
      <div className="ai-input-row">
        {!mcpRuntime && <button
          className="btn btn-icon btn-sm"
          onClick={() => fileInputRef.current?.click()}
          title={t('aiWorkflow.input.attachFileTitle')}
        >
          <Icon name="paperclip" size={14} />
        </button>}
        {!mcpRuntime && <input
          ref={fileInputRef}
          type="file"
          style={{ display: 'none' }}
          multiple
          onChange={handleFileSelect}
        />}
        <input
          type="text"
          className="text-input"
          style={{ flex: 1 }}
          value={input}
          onChange={e => handleInputChange(e.target.value)}
          onKeyDown={handleInputKeyDown}
          onPaste={mcpRuntime ? undefined : handlePaste}
          placeholder={t(mcpRuntime ? 'aiWorkflow.input.hostPlaceholder' : 'aiWorkflow.input.placeholder')}
          disabled={sending}
        />
        {sending && !mcpRuntime ? (
          <button className="btn btn-secondary" onClick={stop} title={t('aiWorkflow.generation.stopTitle')}>
            {t('aiWorkflow.generation.stop')}
          </button>
        ) : (
          <button className="btn btn-primary" onClick={send} disabled={sending}>
            {t('aiWorkflow.input.send')}
          </button>
        )}
      </div>
    </div>
  );

  // In the drawer an Escape that nothing inside used closes the assistant (the
  // right dock's rule), and closing unmounts this chat. One key press must not
  // cost an unsent message, its attached files or a reply that is on its way,
  // nor may the Escape that cancels an input method's composition: the key is
  // claimed here then, wherever in the drawer the focus is (it does not reach
  // the canvas either), and the assistant closes from its own buttons. The
  // popped-out window is not drawn inside the drawer: its Escape puts the chat
  // back, which loses nothing.
  const keepOnEscape = (e: React.KeyboardEvent<HTMLDivElement>) => {
    if (e.key !== 'Escape' || e.defaultPrevented || !e.currentTarget.contains(e.target as Node)) return;
    if (!e.nativeEvent.isComposing && !sending && input.trim() === '' && attachments.length === 0) return;
    e.preventDefault();
    e.stopPropagation();
  };

  // The popped-out window is a modal dialog: Escape or a click beside it puts
  // the chat back in the drawer. While the assistant is out of sight (the
  // window has no room for it) the chat waits, hidden, in the drawer and
  // comes back popped out.
  if (isPoppedOut && !presentationHidden) {
    return (
      <Dialog
        title={t('aiWorkflow.title')}
        hideTitle
        className="ai-popout"
        maxHeight="88vh"
        initialFocus=".ai-input-row input[type='text']"
        onClose={() => setIsPoppedOut(false)}
      >
        {renderHeader(true)}
        <div className="ai-popout-content">
          <aside className="ai-popout-sidebar">
            <div className="ai-session-menu-header">
              <strong>{t('aiWorkflow.sessions.menuTitle')}</strong>
              <button className="btn btn-primary btn-sm" onClick={createNewSession}>
                <Icon name="plus" size={12} /> {t('aiWorkflow.sessions.newSession')}
              </button>
            </div>
            <div className="ai-session-list">{sessionItems}</div>
          </aside>
          <div className="ai-popout-main">
            {chatBody}
            {chatFooter}
          </div>
        </div>
      </Dialog>
    );
  }

  return (
    <div
      ref={drawerRef}
      className={`ai-drawer ${isResizing ? 'ai-drawer-resizing' : ''}`}
      style={viewportWidth > DRAWER_FULL_WIDTH_BREAKPOINT ? { width: shownWidth } : undefined}
      onClick={e => e.stopPropagation()}
      onKeyDown={keepOnEscape}
    >
      <div className="ai-drawer-resize-handle" onMouseDown={startResize} />

      {/* Header */}
      {renderHeader(false)}

      {showMenu && (
        <Menu
          items={sessionMenuItems}
          anchorRef={sessionsButtonRef}
          label={t('aiWorkflow.sessions.menuTitle')}
          className="ai-session-menu"
          onClose={() => setShowMenu(false)}
        />
      )}

      {/* Body */}
      {chatBody}

      {/* Footer */}
      {chatFooter}
    </div>
  );
}

/** What the row of a run tool says about a run the assistant proposed, by where the person's decision stands. */
const PROPOSAL_ROW_TEXT: Record<RunProposalState, string> = {
  waiting: 'aiWorkflow.steps.proposed',
  started: 'aiWorkflow.steps.proposedStarted',
  notNow: 'aiWorkflow.steps.proposedNotNow',
  replaced: 'aiWorkflow.steps.proposedReplaced',
  past: 'aiWorkflow.steps.proposedPast',
};

/** What a tool was given or answered as text, without the passwords and keys typed into the steps it holds. */
function shownJson(value: unknown): string {
  return JSON.stringify(hideSecrets(value, getCommandContext()?.services.nodeCatalog()), null, 2);
}

function StepRenderer({ step, onApply, toolOutcome, applyDisabled, statusOutcome, elsewhere = null, onShowWorkflow }: {
  step: ChatStep;
  onApply: (step: ChatStep) => void;
  toolOutcome?: ReturnType<typeof toolResultState> | { proposal: RunProposalState };
  applyDisabled?: boolean;
  statusOutcome?: 'received' | 'error' | 'ended';
  /** A proposal made for another workflow than the one on screen: that one, and whether a tab holds it. */
  elsewhere?: (WorkflowTabRef & { open: boolean }) | null;
  onShowWorkflow?: (id: string) => void;
}) {
  const { t } = useTranslation();
  const [expanded, setExpanded] = useState(false);

  switch (step.type) {
    case 'status':
      return <div className="ai-step-status">
        <Icon name={statusOutcome === 'received' ? 'check' : statusOutcome === 'error' ? 'warning' : 'clock'} size={12} />
        {statusOutcome === 'received' ? t('aiWorkflow.steps.modelReceived')
          : statusOutcome === 'error' ? t('aiWorkflow.steps.modelFailed')
            : statusOutcome === 'ended' ? t('aiWorkflow.steps.modelEnded') : step.content}
      </div>;

    case 'commentary':
      return <div className="ai-step-commentary">
        <strong>{t('aiWorkflow.steps.assistantUpdate')}</strong>
        <div className="ai-markdown" dangerouslySetInnerHTML={{ __html: renderMarkdownToHtml(step.content) }} />
      </div>;

    case 'error':
      return <div className="ai-step-error" role="alert">
        <Icon name="warning" size={12} /> {t('aiWorkflow.error.backend', { message: step.content })}
        <div className="ai-error-hint">{t('aiWorkflow.error.hint')}</div>
      </div>;

    case 'thinking':
      return (
        <div className="ai-step-thinking">
          <button className="ai-step-toggle" onClick={() => setExpanded(!expanded)}>
            <Icon name="lightbulb" size={12} />
            {expanded ? t('aiWorkflow.steps.hideActivity') : t('aiWorkflow.steps.showActivity')}
          </button>
          {expanded && <pre className="ai-step-pre">{step.content}</pre>}
        </div>
      );

    case 'tool_call':
      return (
        <div className="ai-step-tool-call">
          <button className="ai-step-header ai-step-expand" onClick={() => setExpanded(!expanded)} aria-expanded={expanded}>
            <Icon name="settings" size={12} />
            <span className="ai-step-name" title={step.name}>{displayToolName(step.name, t('aiWorkflow.steps.tool'))}</span>
            <span className="ai-step-state">{t(typeof toolOutcome === 'object' ? PROPOSAL_ROW_TEXT[toolOutcome.proposal] : toolOutcome === 'cancelled' ? 'aiWorkflow.steps.cancelled' : toolOutcome === 'error' ? 'aiWorkflow.steps.failed' : toolOutcome ? 'aiWorkflow.steps.completed' : 'aiWorkflow.steps.running')}</span>
          </button>
          {expanded && <pre className="ai-step-pre">{shownJson(step.arguments)}</pre>}
        </div>
      );

    case 'tool_result':
      return (
        <div className={`ai-step-tool-result ${step.status === 'error' ? 'failed' : ''}`}>
          <button className="ai-step-header ai-step-expand" onClick={() => setExpanded(!expanded)} aria-expanded={expanded}>
            <Icon name={toolResultState(step) === 'completed' ? 'check' : 'warning'} size={12} />
            <span className="ai-step-name" title={step.name}>{t('aiWorkflow.steps.toolResult', { name: displayToolName(step.name, t('aiWorkflow.steps.tool')) })}</span>
            <span className="ai-step-state">{t(toolResultState(step) === 'cancelled' ? 'aiWorkflow.steps.cancelled' : toolResultState(step) === 'error' ? 'aiWorkflow.steps.failed' : 'aiWorkflow.steps.completed')}</span>
            {typeof step.duration_ms === 'number' && <span>{(step.duration_ms / 1000).toFixed(1)}s</span>}
          </button>
          {expanded && <pre className="ai-step-pre">{shownJson(step.result)}</pre>}
        </div>
      );

    case 'propose_changes':
      return (
        <div className="ai-step-propose">
          <div className="ai-step-propose-header">
            <Icon name="edit" size={14} />
            <strong>{t('aiWorkflow.steps.proposedChanges')}</strong>
          </div>
          <p className="ai-step-propose-desc">{step.description || t('aiWorkflow.steps.proposalFallbackDescription')}</p>
          {step.workflow && elsewhere && (
            <p className="ai-step-propose-elsewhere" role="note">
              <Icon name="info" size={12} />
              <span>{t(elsewhere.open ? 'aiWorkflow.steps.madeForOtherWorkflow' : 'aiWorkflow.steps.madeForClosedWorkflow', { name: elsewhere.name })}</span>
            </p>
          )}
          {step.workflow && (
            <div className="ai-step-propose-actions">
              {!elsewhere && (
                <button className="btn btn-primary btn-sm" disabled={applyDisabled} onClick={() => onApply(step)}>
                  {t('aiWorkflow.steps.applyChanges')}
                </button>
              )}
              {elsewhere?.open && onShowWorkflow && (
                <button className="btn btn-primary btn-sm ai-step-propose-go" onClick={() => onShowWorkflow(elsewhere.id)}>
                  {t('aiWorkflow.steps.goToWorkflow', { name: elsewhere.name })}
                </button>
              )}
              <button
                className="btn btn-sm"
                onClick={async () => {
                  const payload = JSON.stringify({
                    nodes: step.workflow?.nodes || [],
                    edges: step.workflow?.edges || [],
                  });
                  const text = `bionodulo_clipboard:${payload}`;
                  try {
                    await navigator.clipboard.writeText(text);
                    setExpanded(true);
                  } catch { /* ignore */ }
                }}
              >
                <Icon name="copy" size={10} /> {t('aiWorkflow.steps.copyToCanvas')}
              </button>
              <button className="btn btn-sm" onClick={() => setExpanded(true)}>
                {t('aiWorkflow.steps.previewJson')}
              </button>
            </div>
          )}
          {expanded && step.workflow && (
            <pre className="ai-step-pre" style={{ maxHeight: 300, overflow: 'auto' }}>
              {shownJson(step.workflow)}
            </pre>
          )}
        </div>
      );

    case 'reply':
    case 'reply_delta':
    default:
      return (
        <div
          className="ai-step-reply ai-markdown"
          dangerouslySetInnerHTML={{ __html: renderMarkdownToHtml(step.content) }}
        />
      );
  }
}

function stringValueOrFallback(value: unknown, fallback: string): string {
  return typeof value === 'string' && value.trim() ? value : fallback;
}

function sanitizeWorkflow(raw: Record<string, unknown>, fallback: Workflow | undefined, fallbackName: string): Workflow {
  // A result an assistant of an older engine drafted may list its frames as groups.
  const { nodes, edges } = framesFromLegacyGroups({
    ...raw,
    nodes: Array.isArray(raw.nodes) ? raw.nodes as Workflow['nodes'] : [],
    edges: Array.isArray(raw.edges) ? raw.edges as Workflow['edges'] : [],
  });
  return {
    id: typeof raw.id === 'string' ? raw.id : fallback?.id,
    version: stringValueOrFallback(raw.version, fallback?.version || '2.0'),
    app: stringValueOrFallback(raw.app, fallback?.app || 'bionodulo'),
    name: stringValueOrFallback(raw.name, fallback?.name || fallbackName),
    description: stringValueOrFallback(raw.description, fallback?.description || ''),
    nodes,
    edges,
    outputs: (raw.outputs as Record<string, string>) || {},
    environment: (raw.environment as Record<string, unknown>) || undefined,
    dependencies: (raw.dependencies as Record<string, string>) || undefined,
  } as Workflow;
}
