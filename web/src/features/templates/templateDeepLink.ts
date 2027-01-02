// ?template=<id> opens a template directly, so a page elsewhere (the
// website's gallery) can link into the editor. The local app and the hosted
// editor serve the same template list, so a link works in both.

import { atom, getDefaultStore } from 'jotai';
import { useEffect, useRef, useState } from 'react';
import { openPanel } from '../layout/layoutActions';
import { openPanelsAtom } from '../../state/layoutAtoms';
import { logError } from '../../state/logging';
import { recordTemplateUse } from '../../state/templateUsage';
import type { TemplateInfo } from '../../types';
import { fetchTemplateList } from './templateList';

export const TEMPLATE_PARAM = 'template';
// A template id is its file stem; anything else is not a template id and is
// ignored rather than echoed into a message.
const TEMPLATE_ID = /^[A-Za-z0-9_.-]{1,80}$/;

/** The template a link asks for, or null when it names none or a malformed one. */
export function readTemplateDeepLink(search: string): string | null {
  const id = new URLSearchParams(search).get(TEMPLATE_PARAM);
  return id !== null && TEMPLATE_ID.test(id) ? id : null;
}

/** Takes ?template= out of the address bar, keeping the rest, so a reload does not open it again. */
export function clearTemplateDeepLink(): void {
  const url = new URL(window.location.href);
  if (!url.searchParams.has(TEMPLATE_PARAM)) return;
  url.searchParams.delete(TEMPLATE_PARAM);
  window.history.replaceState(window.history.state, '', `${url.pathname}${url.search}${url.hash}`);
}

export interface TemplateDeepLinkActions {
  listTemplates(): Promise<TemplateInfo[]>;
  /**
   * Opens the template: into the open tab only when that tab is blank and
   * untouched, else in a new tab. Resolves false when nothing was opened,
   * because the page went to another account while the template was on its way.
   */
  loadTemplate(template: TemplateInfo): Promise<boolean>;
  notFound(id: string): void;
}

export type TemplateDeepLinkResult = 'loaded' | 'kept' | 'missing';

/** Opens the template `id` names, never over a workflow that is open. */
export async function openTemplateDeepLink(id: string, actions: TemplateDeepLinkActions): Promise<TemplateDeepLinkResult> {
  const template = (await actions.listTemplates()).find(candidate => candidate.id === id);
  if (!template) {
    actions.notFound(id);
    return 'missing';
  }
  if (!await actions.loadTemplate(template)) return 'kept';
  recordTemplateUse(template.id);
  return 'loaded';
}

/**
 * The template a link named that does not exist. The gallery that link opened
 * says so at its top: a toast would sit under the gallery's backdrop.
 */
export const missingTemplateAtom = atom<string | null>(null);

/** An unknown id opens the gallery, which says so, and where the user can pick another. */
function templateNotFound(id: string): void {
  const store = getDefaultStore();
  store.set(missingTemplateAtom, id);
  openPanel('templates');
  // The notice is about this link only: the gallery opened later has none.
  const unsubscribe = store.sub(openPanelsAtom, () => {
    if (store.get(openPanelsAtom).includes('templates')) return;
    unsubscribe();
    store.set(missingTemplateAtom, null);
  });
}

/**
 * Reads ?template= when the editor starts and opens that template once
 * `ready` turns true (settings, config and the open tabs restored), then
 * removes the parameter. It runs once per page load, and again for the
 * account that arrived while the template was on its way.
 */
export function useTemplateDeepLink(ready: boolean, loadTemplate: (template: TemplateInfo) => Promise<boolean>): void {
  const requested = useRef<string | null | undefined>(undefined);
  if (requested.current === undefined) requested.current = readTemplateDeepLink(window.location.search);
  const load = useRef(loadTemplate);
  load.current = loadTemplate;
  const [kept, setKept] = useState(0);

  useEffect(() => {
    const id = requested.current;
    if (!ready || !id) return;
    requested.current = null;
    void openTemplateDeepLink(id, {
      listTemplates: async () => (await fetchTemplateList()).templates,
      loadTemplate: template => load.current(template),
      notFound: templateNotFound,
    })
      .catch((err: unknown) => logError('templates.deepLink', err))
      .then(result => {
        if (result !== 'kept') return clearTemplateDeepLink();
        requested.current = id;
        setKept(times => times + 1);
      });
  }, [ready, kept]);
}
