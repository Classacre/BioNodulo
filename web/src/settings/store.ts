import { useCallback, useEffect, useSyncExternalStore } from 'react';
import { apiGet, apiPost } from '../api/client';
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

/** Changes made within this window go to the backend in one request. */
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
let editorMode = Boolean(import.meta.env.VITE_EDITOR_API_BASE);

let values: Record<string, unknown> = loadLocal();
let ready = false;
let fetchStarted = false;
let pending: Record<string, unknown> = {};
let flushTimer: ReturnType<typeof setTimeout> | null = null;
let pageHideHooked = false;

const keyListeners = new Map<string, Set<Listener>>();
const readyListeners = new Set<Listener>();
const editorModeListeners = new Set<Listener>();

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
      return typeof raw === 'string' && definition.options.some(option => option.value === raw) ? raw : definition.default;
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

/** Sends collected changes to the backend now. */
function flushRemote(keepalive = false): void {
  if (flushTimer) clearTimeout(flushTimer);
  flushTimer = null;
  const body = pending;
  pending = {};
  if (editorMode || Object.keys(body).length === 0) return;
  // Fire-and-forget: the UI already shows the new value and the editor must
  // keep working while the backend is unreachable.
  void apiPost('/api/settings', { settings: body }, keepalive ? { keepalive: true } : {}).catch(() => { /* offline */ });
}

// The backend copy is what the engine and the AI routes read, and on the
// desktop app it is also what survives a change of port (a new origin starts
// with empty localStorage), so every stored setting is sent.
function queueRemote(partial: Record<string, unknown>): void {
  if (editorMode || Object.keys(partial).length === 0) return;
  Object.assign(pending, partial);
  if (!pageHideHooked && typeof window !== 'undefined') {
    pageHideHooked = true;
    window.addEventListener('pagehide', () => flushRemote(true));
  }
  // A fixed window from the first change rather than a debounce: dragging a
  // slider must not postpone the write for as long as the drag lasts.
  flushTimer ??= setTimeout(() => flushRemote(), REMOTE_WRITE_DELAY_MS);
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
        // A change the user made while the request was in flight is newer.
        if (key in pending) continue;
        let value = raw;
        if (SECRET_SETTING_KEYS.has(key)) value = typeof raw === 'string' && raw !== '' ? SECRET_IS_SET : '';
        else if (typeof raw === 'string' && MASKED.test(raw)) continue;
        if (Object.is(next[key], value)) continue;
        next[key] = value;
        changed.push(key);
      }
      if (changed.length === 0) return;
      values = next;
      saveLocal(values);
      notify(changed);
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

export function setSettingsEditorMode(value: boolean): void {
  if (editorMode === value) return;
  editorMode = value;
  if (value) {
    if (flushTimer) clearTimeout(flushTimer);
    flushTimer = null;
    pending = {};
  }
  editorModeListeners.forEach(listener => listener());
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
