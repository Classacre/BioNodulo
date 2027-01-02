import { render, renderHook, screen, waitFor } from '@testing-library/react';
import { createElement } from 'react';
import { getDefaultStore } from 'jotai';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import TemplatesPanel from '../components/panels/TemplatesPanel';
import { closePanel } from '../features/layout/layoutActions';
import {
  clearTemplateDeepLink, missingTemplateAtom, openTemplateDeepLink, readTemplateDeepLink, useTemplateDeepLink,
} from '../features/templates/templateDeepLink';
import { setLanguage } from '../i18n';
import { dismissAllNotifications, getNotificationsSnapshot } from '../state/notifications';
import { openPanelsAtom } from '../state/layoutAtoms';
import { getTemplateUsageMap } from '../state/templateUsage';
import type { TemplateInfo } from '../types';

const loggingMock = vi.hoisted(() => ({ logError: vi.fn() }));
vi.mock('../state/logging', () => loggingMock);

const FASTQ: TemplateInfo = {
  id: 'fastq_qc_pipeline', name: 'FASTQ QC Pipeline', filename: 'fastq_qc_pipeline.json',
  description: '', category: 'Quality Control', tags: [], tools: [], node_count: 9,
};

const store = getDefaultStore();

function stubTemplateList(templates: unknown[]) {
  return vi.spyOn(globalThis, 'fetch').mockImplementation(async (input: RequestInfo | URL) => {
    const url = typeof input === 'string' ? input : input.toString();
    if (url.endsWith('/api/workflow_templates')) {
      return new Response(JSON.stringify({ templates }), { status: 200, headers: { 'Content-Type': 'application/json' } });
    }
    return new Response('{}', { status: 200, headers: { 'Content-Type': 'application/json' } });
  });
}

describe('reading ?template=', () => {
  it('accepts a template id', () => {
    expect(readTemplateDeepLink('?template=fastq_qc_pipeline')).toBe('fastq_qc_pipeline');
    expect(readTemplateDeepLink('?a=1&template=rna-seq.v2&b=2')).toBe('rna-seq.v2');
  });

  it('ignores a value that is not a template id', () => {
    expect(readTemplateDeepLink('')).toBeNull();
    expect(readTemplateDeepLink('?template=')).toBeNull();
    expect(readTemplateDeepLink('?template=../secrets')).toBeNull();
    expect(readTemplateDeepLink('?template=%3Cimg%20src%3Dx%3E')).toBeNull();
    expect(readTemplateDeepLink(`?template=${'a'.repeat(81)}`)).toBeNull();
    expect(readTemplateDeepLink(`?template=${'a'.repeat(80)}`)).toBe('a'.repeat(80));
  });

  it('removes only the parameter from the address bar', () => {
    window.history.replaceState(null, '', '/build?workflow=wf-1&template=fastq_qc_pipeline#share');
    clearTemplateDeepLink();
    expect(`${window.location.pathname}${window.location.search}${window.location.hash}`).toBe('/build?workflow=wf-1#share');
    window.history.replaceState(null, '', '/');
  });
});

describe('opening the template a link names', () => {
  it('loads it with the gallery action', async () => {
    const loadTemplate = vi.fn(async () => true);
    const notFound = vi.fn();
    await expect(openTemplateDeepLink('fastq_qc_pipeline', { listTemplates: async () => [FASTQ], loadTemplate, notFound }))
      .resolves.toBe('loaded');
    expect(loadTemplate).toHaveBeenCalledExactlyOnceWith(FASTQ);
    expect(notFound).not.toHaveBeenCalled();
  });

  it('reports an id that is not in the list', async () => {
    const loadTemplate = vi.fn(async () => true);
    const notFound = vi.fn();
    await expect(openTemplateDeepLink('nope', { listTemplates: async () => [FASTQ], loadTemplate, notFound }))
      .resolves.toBe('missing');
    expect(loadTemplate).not.toHaveBeenCalled();
    expect(notFound).toHaveBeenCalledExactlyOnceWith('nope');
  });

  it('says when the user kept the open workflow', async () => {
    await expect(openTemplateDeepLink('fastq_qc_pipeline', {
      listTemplates: async () => [FASTQ], loadTemplate: async () => false, notFound: vi.fn(),
    })).resolves.toBe('kept');
  });
});

describe('the boot hook', () => {
  let fetchSpy: ReturnType<typeof stubTemplateList>;

  beforeEach(async () => {
    await setLanguage('en');
    fetchSpy = stubTemplateList([{ ...FASTQ }]);
  });

  afterEach(() => {
    fetchSpy.mockRestore();
    window.history.replaceState(null, '', '/');
    dismissAllNotifications();
    store.set(openPanelsAtom, []);
    store.set(missingTemplateAtom, null);
    localStorage.clear();
  });

  it('waits until the editor is ready, loads the template once and drops the parameter', async () => {
    window.history.replaceState(null, '', '/?template=fastq_qc_pipeline');
    const loadTemplate = vi.fn(async () => true);
    const { rerender } = renderHook(({ ready }) => useTemplateDeepLink(ready, loadTemplate), { initialProps: { ready: false } });
    await new Promise(resolve => setTimeout(resolve, 0));
    expect(fetchSpy).not.toHaveBeenCalled();
    expect(loadTemplate).not.toHaveBeenCalled();

    rerender({ ready: true });
    await waitFor(() => expect(window.location.search).toBe(''));
    expect(loadTemplate).toHaveBeenCalledExactlyOnceWith(expect.objectContaining({ id: 'fastq_qc_pipeline', filename: 'fastq_qc_pipeline.json' }));
    expect(getTemplateUsageMap().fastq_qc_pipeline?.count).toBe(1);

    rerender({ ready: false });
    rerender({ ready: true });
    await new Promise(resolve => setTimeout(resolve, 0));
    expect(loadTemplate).toHaveBeenCalledTimes(1);
  });

  it.each([
    ['is there already', [true]],
    ['is still being read', [false, true]],
  ])('follows the link again for an account that arrived on the way and %s', async (_state, then) => {
    stubTemplateList([FASTQ]);
    window.history.replaceState(null, '', '/?template=fastq_qc_pipeline&keep=1');
    const late = vi.fn(async () => true);
    let arrive!: (opened: boolean) => void;
    const first = vi.fn(() => new Promise<boolean>(resolve => { arrive = resolve; }));
    const { rerender } = renderHook(({ ready, load }) => useTemplateDeepLink(ready, load), { initialProps: { ready: true, load: first } });
    await waitFor(() => expect(first).toHaveBeenCalledOnce());
    rerender({ ready: then[0], load: late });
    arrive(false);
    await new Promise(resolve => setTimeout(resolve, 20));
    if (!then[0]) {
      expect(late).not.toHaveBeenCalled();
      expect(window.location.search).toContain('template=');
      rerender({ ready: true, load: late });
    }
    await waitFor(() => expect(late).toHaveBeenCalledExactlyOnceWith(expect.objectContaining({ id: 'fastq_qc_pipeline' })));
    await waitFor(() => expect(window.location.search).toBe('?keep=1'));
    expect(first).toHaveBeenCalledOnce();
  });

  it('opens the gallery for an unknown id, which says so at its top, until it is closed', async () => {
    window.history.replaceState(null, '', '/?template=nope');
    const loadTemplate = vi.fn(async () => true);
    renderHook(() => useTemplateDeepLink(true, loadTemplate));
    await waitFor(() => expect(window.location.search).toBe(''));
    expect(loadTemplate).not.toHaveBeenCalled();
    expect(store.get(openPanelsAtom)).toEqual(['templates']);
    // Not a toast: that would be drawn under the gallery's backdrop.
    expect(getNotificationsSnapshot()).toEqual([]);

    const gallery = render(createElement(TemplatesPanel, { onClose: () => closePanel('templates'), onLoadTemplate: loadTemplate }));
    const notice = screen.getByRole('alert');
    expect(notice).toHaveTextContent('Template nope was not found');
    expect(screen.getByRole('dialog', { name: 'Templates' })).toContainElement(notice);
    expect(notice.compareDocumentPosition(screen.getByRole('textbox', { name: 'Search templates' })) & Node.DOCUMENT_POSITION_FOLLOWING)
      .toBeTruthy();
    await waitFor(() => expect(screen.getByTitle('Load FASTQ QC Pipeline')).toBeInTheDocument());

    // The notice was about that link: the gallery opened again has none.
    closePanel('templates');
    gallery.unmount();
    expect(store.get(missingTemplateAtom)).toBeNull();
    render(createElement(TemplatesPanel, { onClose: () => undefined, onLoadTemplate: loadTemplate }));
    expect(screen.queryByRole('alert')).toBeNull();
  });

  it('ignores a malformed parameter', async () => {
    window.history.replaceState(null, '', '/?template=%3Cscript%3E');
    const loadTemplate = vi.fn(async () => true);
    renderHook(() => useTemplateDeepLink(true, loadTemplate));
    await new Promise(resolve => setTimeout(resolve, 0));
    expect(fetchSpy).not.toHaveBeenCalled();
    expect(loadTemplate).not.toHaveBeenCalled();
    expect(getNotificationsSnapshot()).toEqual([]);
  });
});
