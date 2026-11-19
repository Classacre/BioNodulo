// Snippet library: a flat copy of one or more nodes + their interconnecting
// edges captured under a name. Unlike a subgraph (which collapses a selection
// into one composite node), a snippet stamps the original nodes back onto the
// canvas with fresh ids (through the canvas clipboard's paste) — useful for
// "I want this exact 4-node QC sub-pipeline somewhere else in the workflow."

import type { WorkflowNode, WorkflowEdge } from '../types';
import { browserStorageKey, LOCAL_BROWSER_STORAGE_SCOPE, type BrowserStorageScope } from '../utils/browserStorageScope';

const STORAGE_KEY = 'bionodulo.workflowSnippets';
const MAX_ENTRIES = 100;

export interface WorkflowSnippet {
  id: string;
  name: string;
  description?: string;
  createdAt: number;
  nodes: WorkflowNode[];
  edges: WorkflowEdge[];
}

function readStorage(scope: BrowserStorageScope): WorkflowSnippet[] {
  if (typeof window === 'undefined') return [];
  const key = browserStorageKey(STORAGE_KEY, scope);
  if (!key) return [];
  try {
    const raw = window.localStorage.getItem(key);
    if (!raw) return [];
    const parsed = JSON.parse(raw) as unknown;
    if (!Array.isArray(parsed)) return [];
    return parsed
      .filter((entry): entry is WorkflowSnippet => (
        Boolean(entry)
        && typeof entry === 'object'
        && typeof (entry as WorkflowSnippet).id === 'string'
        && typeof (entry as WorkflowSnippet).name === 'string'
        && Array.isArray((entry as WorkflowSnippet).nodes)
      ))
      .slice(0, MAX_ENTRIES);
  } catch {
    return [];
  }
}

function writeStorage(entries: WorkflowSnippet[], scope: BrowserStorageScope): void {
  if (typeof window === 'undefined') return;
  const key = browserStorageKey(STORAGE_KEY, scope);
  if (!key) return;
  try {
    window.localStorage.setItem(key, JSON.stringify(entries.slice(0, MAX_ENTRIES)));
  } catch {
    /* quota; the library is a convenience */
  }
}

export function listWorkflowSnippets(scope = LOCAL_BROWSER_STORAGE_SCOPE): WorkflowSnippet[] {
  return readStorage(scope).sort((a, b) => b.createdAt - a.createdAt);
}

export function saveWorkflowSnippet(snippet: Omit<WorkflowSnippet, 'id' | 'createdAt'>, scope = LOCAL_BROWSER_STORAGE_SCOPE): WorkflowSnippet {
  const entry: WorkflowSnippet = {
    ...snippet,
    id: `snippet_${Date.now()}_${Math.random().toString(36).slice(2, 7)}`,
    createdAt: Date.now(),
  };
  const existing = readStorage(scope);
  writeStorage([entry, ...existing], scope);
  return entry;
}

export function deleteWorkflowSnippet(id: string, scope = LOCAL_BROWSER_STORAGE_SCOPE): void {
  const existing = readStorage(scope);
  writeStorage(existing.filter(entry => entry.id !== id), scope);
}
