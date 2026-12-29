import { useCallback, useEffect, useSyncExternalStore } from 'react';
import { apiGet, apiPost } from '../api/client';
import { onQuickTunnel } from '../collab/shareLinks';
import { isHostedEditorBuild } from '../hostedBuild';
import {
  DEFAULT_SETTINGS,
  SECRET_SETTING_KEYS,
  getSettingDefinition,
  type SettingKey,
  type SettingValue,
  type SettingValues,
  type StoredSettingDefinition,
} from './schema';

const STORAGE_KEY = 'bionodulo.settings';

/**
 * A change goes to the backend at once; the changes that follow it within
 * this window go together in one request at its end.
 */
export const REMOTE_WRITE_DELAY_MS = 400;

/**
 * What a read of a stored secret returns. The backend masks secrets as a run
 * of asterisks on GET, so this is also what it would send back.
 */
export const SECRET_IS_SET = '***';
const MASKED = /^\*+$/;

type Listener = () => void;

function withoutSecrets(settings: Record<string, unknown>): Record<string, unknown> {
  const copy = { ...settings };
  for (const key of SECRET_SETTING_KEYS) delete copy[key];
  return copy;
}

function saveLocal(settings: Record<string, unknown>): void {
  try { localStorage.setItem(STORAGE_KEY, JSON.stringify(withoutSecrets(settings))); } catch { /* storage full or blocked */ }
}

function loadLocal(): Record<string, unknown> {
  let stored: Record<string, unknown> = {};
  try {
    const parsed: unknown = JSON.parse(localStorage.getItem(STORAGE_KEY) || 'null');
    if (parsed && typeof parsed === 'object' && !Array.isArray(parsed)) stored = parsed as Record<string, unknown>;
  } catch { /* unreadable: start from the defaults */ }
  // Earlier versions kept the LLM API key here in plain text. The backend has
  // its own copy (every edit was sent to it), so drop the browser one.
  if ([...SECRET_SETTING_KEYS].some(key => key in stored)) {
    stored = withoutSecrets(stored);
    saveLocal(stored);
  }
  return { ...DEFAULT_SETTINGS, ...stored };
}

// In the cloud editor there is no persistent backend for user settings: the
// stateless Lambda writes to ephemeral disk that is gone on the next
// invocation, and its GET would clobber localStorage with defaults. So editor
// mode is localStorage-only: no remote GET, no remote POST. Seeded from the
// build-time editor flag so the first mount already knows (the settings GET
// would otherwise race /api/config); useCloudConfig confirms it at runtime.
let editorMode = isHostedEditorBuild();
// A page on a quick tunnel address may be a guest of someone else's host,
// which refuses it the settings: only that host's config says (also for a
// page reloaded without its invitation), so the backend's copy is asked for
// once the config has set the mode.
let modeKnown = !onQuickTunnel();

let values: Record<string, unknown> = loadLocal();
let ready = false;
// Whether the values here are the backend's own: its copy was read, and no
// write since then was lost on the way.
let asBackend = false;
let fetchStarted = false;
let pending: Record<string, unknown> = {};
let flushTimer: ReturnType<typeof setTimeout> | null = null;
let pageExitHooked = false;
// Keys written in this page: newer than whatever the backend's copy says.
const writtenHere = new Set<string>();
// Requests not answered yet; sent again on the way out, since leaving the page
// may cut them off.
const unanswered = new Set<Record<string, unknown>>();

const keyListeners = new Map<string, Set<Listener>>();
const readyListeners = new Set<Listener>();
const editorModeListeners = new Set<Listener>();
const asBackendListeners = new Set<Listener>();

function setAsBackend(value: boolean): void {
  if (asBackend === value) return;
  asBackend = value;
  asBackendListeners.forEach(listener => listener());
}

function notify(keys: Iterable<string>): void {
  for (const key of keys) keyListeners.get(key)?.forEach(listener => listener());
}

function coerce(definition: StoredSettingDefinition, raw: unknown): unknown {
  switch (definition.type) {
    case 'boolean':
      if (typeof raw === 'boolean') return raw;
      if (typeof raw === 'string') return raw === 'true' || raw === '1';
      if (raw === undefined || raw === null) return definition.default;
      return Boolean(raw);
    case 'number': {
      const parsed = typeof raw === 'string' && raw.trim() !== '' ? Number(raw) : raw;
      return typeof parsed === 'number' && Number.isFinite(parsed) ? parsed : definition.default;
    }
    case 'select':
      return typeof raw === 'string' && definition.values.includes(raw) ? raw : definition.default;
    case 'secret':
      return typeof raw === 'string' && raw !== '' ? SECRET_IS_SET : '';
    case 'string':
      return typeof raw === 'string' ? raw : definition.default;
  }
}

/** Current value of a setting, without subscribing. */
export function getSetting<K extends SettingKey>(key: K): SettingValue<K> {
  const definition = getSettingDefinition(key);
  return (definition ? coerce(definition, values[key]) : values[key]) as SettingValue<K>;
}

function send(body: Record<string, unknown>, keepalive: boolean): void {
  if (editorMode || !modeKnown || Object.keys(body).length === 0) return;
  unanswered.add(body);
  // Fire-and-forget: the UI already shows the new value and the editor must
  // keep working while the backend is unreachable.
  void apiPost('/api/settings', { settings: body }, keepalive ? { keepalive: true } : {})
    .catch(() => setAsBackend(false)) // offline
    .finally(() => unanswered.delete(body));
}

function sendPending(): void {
  const body = pending;
  pending = {};
  send(body, false);
}

// The page is going away or out of sight (a closed window, a hidden tab, an
// app switched away from): send what is collected, and what is still on its
// way, with keepalive so the request outlives the page.
function flushOnExit(): void {
  if (flushTimer) clearTimeout(flushTimer);
  flushTimer = null;
  const body: Record<string, unknown> = {};
  for (const earlier of unanswered) Object.assign(body, earlier);
  Object.assign(body, pending);
  pending = {};
  send(body, true);
}

function hookPageExit(): void {
  if (pageExitHooked || typeof window === 'undefined') return;
  pageExitHooked = true;
  window.addEventListener('pagehide', flushOnExit);
  document.addEventListener('visibilitychange', () => {
    if (document.visibilityState === 'hidden') flushOnExit();
  });
}

// The backend copy is what the engine and the AI routes read, and on the
// desktop app it is also what survives a change of port (a new origin starts
// with empty localStorage), so every stored setting is sent. The first change
// leaves at once, so a toggle followed by closing the window is already on
// its way; the window after it batches a slider drag into a few requests.
function queueRemote(partial: Record<string, unknown>): void {
  if (editorMode || Object.keys(partial).length === 0) return;
  for (const key of Object.keys(partial)) writtenHere.add(key);
  Object.assign(pending, partial);
  hookPageExit();
  // Held until the mode is known: then sent, or dropped for a page whose host keeps none.
  if (flushTimer || !modeKnown) return;
  sendPending();
  openWriteWindow();
}

// A fixed window rather than a debounce: dragging a slider must not postpone
// the write for as long as the drag lasts. A window that ends with changes
// sends them and opens the next one.
function openWriteWindow(): void {
  flushTimer = setTimeout(() => {
    flushTimer = null;
    if (Object.keys(pending).length === 0) return;
    sendPending();
    openWriteWindow();
  }, REMOTE_WRITE_DELAY_MS);
}

function applyChanges(partial: Record<string, unknown>): void {
  const next = { ...values };
  const changed: string[] = [];
  const remote: Record<string, unknown> = {};
  for (const [key, value] of Object.entries(partial)) {
    const definition = getSettingDefinition(key);
    if (definition?.type === 'number' && !(typeof value === 'number' && Number.isFinite(value))) continue;
    if (definition?.type === 'secret') {
      if (typeof value !== 'string' || MASKED.test(value)) continue;
      // Sent even when it was already set: re-entering a key replaces it.
      remote[key] = value;
      const status = value === '' ? '' : SECRET_IS_SET;
      if (next[key] !== status) {
        next[key] = status;
        changed.push(key);
      }
      continue;
    }
    // Sent even when unchanged here: the backend copy may differ (a write that
    // failed while it was unreachable), and the engine reads that copy.
    remote[key] = value;
    if (Object.is(next[key], value)) continue;
    next[key] = value;
    changed.push(key);
  }
  if (changed.length > 0) {
    values = next;
    saveLocal(values);
  }
  queueRemote(remote);
  notify(changed);
}

export function setSetting<K extends SettingKey>(key: K, value: SettingValue<K>): void {
  applyChanges({ [key]: value });
}

export function setSettings(partial: Partial<SettingValues>): void {
  applyChanges(partial);
}

export function subscribeSetting(key: SettingKey, listener: Listener): () => void {
  let listeners = keyListeners.get(key);
  if (!listeners) {
    listeners = new Set();
    keyListeners.set(key, listeners);
  }
  listeners.add(listener);
  return () => { listeners.delete(listener); };
}

/** One setting, re-rendering only when that setting changes. */
export function useSetting<K extends SettingKey>(key: K): [SettingValue<K>, (value: SettingValue<K>) => void] {
  const subscribe = useCallback((listener: Listener) => subscribeSetting(key, listener), [key]);
  const value = useSyncExternalStore(subscribe, () => getSetting(key));
  const set = useCallback((next: SettingValue<K>) => setSetting(key, next), [key]);
  return [value, set];
}

/** Merges the backend's copy over the local one, once per page. */
export function loadServerSettings(): void {
  if (fetchStarted) return;
  fetchStarted = true;
  if (modeKnown) fetchServerSettings();
}

function fetchServerSettings(): void {
  if (editorMode) {
    markReady();
    return;
  }
  apiGet<Record<string, unknown>>('/api/settings')
    .then(data => {
      if (!data || typeof data !== 'object') return;
      const next = { ...values };
      const changed: string[] = [];
      for (const [key, raw] of Object.entries(data)) {
        // A change the user made in this page is newer.
        if (writtenHere.has(key)) continue;
        let value = raw;
        if (SECRET_SETTING_KEYS.has(key)) value = typeof raw === 'string' && raw !== '' ? SECRET_IS_SET : '';
        else if (typeof raw === 'string' && MASKED.test(raw)) continue;
        if (Object.is(next[key], value)) continue;
        next[key] = value;
        changed.push(key);
      }
      if (changed.length > 0) {
        values = next;
        saveLocal(values);
        notify(changed);
      }
      setAsBackend(true);
    })
    .catch(() => { /* offline: keep the local copy */ })
    .finally(markReady);
}

function markReady(): void {
  ready = true;
  readyListeners.forEach(listener => listener());
}

/** True once the backend's settings have been merged (or there is none to wait for). */
export function useSettingsReady(): boolean {
  useEffect(loadServerSettings, []);
  return useSyncExternalStore(
    useCallback((listener: Listener) => {
      readyListeners.add(listener);
      return () => { readyListeners.delete(listener); };
    }, []),
    () => ready,
  );
}

/**
 * True while the settings here are known to be those the backend acts on.
 * False before its copy was read, where it keeps none, and after a write
 * that did not reach it.
 */
export function useSettingsAsBackend(): boolean {
  return useSyncExternalStore(
    useCallback((listener: Listener) => {
      asBackendListeners.add(listener);
      return () => { asBackendListeners.delete(listener); };
    }, []),
    () => asBackend,
  );
}

export function setSettingsEditorMode(value: boolean): void {
  const waited = !modeKnown;
  modeKnown = true;
  if (editorMode !== value) {
    editorMode = value;
    if (value) {
      if (flushTimer) clearTimeout(flushTimer);
      flushTimer = null;
      pending = {};
    }
    editorModeListeners.forEach(listener => listener());
  }
  if (!waited) return;
  if (fetchStarted) fetchServerSettings();
  if (!editorMode && Object.keys(pending).length > 0 && !flushTimer) {
    sendPending();
    openWriteWindow();
  }
}

export function useSettingsEditorMode(): boolean {
  return useSyncExternalStore(
    useCallback((listener: Listener) => {
      editorModeListeners.add(listener);
      return () => { editorModeListeners.delete(listener); };
    }, []),
    () => editorMode,
  );
}
