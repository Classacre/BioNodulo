import { useSyncExternalStore } from 'react';
import type { TFunction } from 'i18next';
import { logError } from '../state/logging';
import { notifyCodeLoadFailure } from '../utils/codeLoadNotice';
import type { CommandContext } from './context';

/** A palette row that is not a command: it exists only as a search result. */
export interface PaletteRow {
  id: string;
  label: string;
  description?: string;
  /**
   * How well the row matched the query, as a node search stage (lower is
   * better). The palette lists these rows before the commands when one of
   * them matched better than any command title did.
   */
  stage?: number;
  run(): void | Promise<void>;
}

/**
 * A source of palette rows computed from the query, for sets too large or too
 * changeable to register as commands (every node type, recent workflows).
 */
export interface PaletteProvider {
  id: string;
  /**
   * Translation key of the heading the rows go under. Rows join the command
   * group with the same heading; otherwise they form a group of their own
   * after the commands.
   */
  groupKey: string;
  /** Placeholder of the search box while the palette lists only this provider. */
  placeholderKey?: string;
  /** What the palette says when this provider alone lists nothing for the query. */
  emptyKey?: string;
  search(query: string, ctx: CommandContext, t: TFunction): PaletteRow[];
}

const providers = new Map<string, PaletteProvider>();
const listeners = new Set<() => void>();
let snapshot: readonly PaletteProvider[] = [];

function emit(): void {
  snapshot = Array.from(providers.values());
  listeners.forEach(listener => listener());
}

export function registerPaletteProvider(provider: PaletteProvider): () => void {
  if (providers.has(provider.id)) {
    throw new Error(`Palette provider "${provider.id}" is already registered`);
  }
  providers.set(provider.id, provider);
  emit();
  return () => {
    if (providers.get(provider.id) !== provider) return;
    providers.delete(provider.id);
    emit();
  };
}

export function listPaletteProviders(): readonly PaletteProvider[] {
  return snapshot;
}

function subscribePaletteProviders(listener: () => void): () => void {
  listeners.add(listener);
  return () => listeners.delete(listener);
}

export function usePaletteProviders(): readonly PaletteProvider[] {
  return useSyncExternalStore(subscribePaletteProviders, listPaletteProviders, listPaletteProviders);
}

/** A provider that throws contributes no rows; the rest of the palette still works. */
export function searchPaletteProvider(
  provider: PaletteProvider, query: string, ctx: CommandContext, t: TFunction,
): PaletteRow[] {
  try {
    return provider.search(query, ctx, t);
  } catch (err) {
    logError(`palette.provider.${provider.id}`, err);
    return [];
  }
}

/** Run a row the way commands run: a failure is logged, not thrown at the caller; code that could not load is said. */
export async function runPaletteRow(provider: PaletteProvider, row: PaletteRow): Promise<void> {
  try {
    await row.run();
  } catch (err) {
    logError(`palette.provider.${provider.id}`, err);
    notifyCodeLoadFailure(err);
  }
}
