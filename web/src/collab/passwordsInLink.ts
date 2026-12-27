// What is said before and after a share link is made for a workflow that holds
// typed passwords: whoever opens the link gets the whole workflow, and the dots
// of a password field hide nothing from them.

import { getDefaultStore } from 'jotai';
import { named, passwordPlaces } from '../features/runs/cloudRunQuestion';
import i18n from '../i18n';
import { nodeCatalogAtom, openWorkflowAtom } from '../state/openTab';
import type { ObjectInfo, Workflow } from '../types';
import '../i18n/locales/en-surfaces/collab';

/** A step that names a password of the credential store holds no more than its name. */
const isNoReference = (value: unknown) => !(typeof value === 'string' && /^\s*credential:\/\//i.test(value));

/** The sentence that names the places with a password; null when there is none. */
export function passwordsInLink(workflow: Workflow, objectInfo: ObjectInfo): string | null {
  const places = passwordPlaces(workflow, {}, objectInfo, isNoReference);
  return places.length > 0 ? i18n.t('collab.linkPassword', { count: places.length, places: named(places) }) : null;
}

/** The same for the workflow on screen, when it is the one with this id. */
export function passwordsInOpenWorkflow(id: string): string | null {
  const store = getDefaultStore();
  const workflow = store.get(openWorkflowAtom);
  return workflow?.id === id ? passwordsInLink(workflow, store.get(nodeCatalogAtom)) : null;
}
