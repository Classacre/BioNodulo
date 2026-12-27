import { afterEach, describe, expect, it, vi } from 'vitest';

const events = vi.hoisted(() => [] as string[]);
const render = vi.hoisted(() => vi.fn(() => { events.push('render'); }));

vi.mock('react-dom/client', () => ({ createRoot: vi.fn(() => ({ render })) }));
vi.mock('../App', () => ({ default: () => null }));
vi.mock('../state/bootLoader', () => ({ bootProgress: vi.fn() }));

/** Anything the boot would have the browser fetch from another host. */
function outsideRequests(): string[] {
  return [...document.head.querySelectorAll<HTMLElement>('link, script')]
    .map(element => element.getAttribute('href') ?? element.getAttribute('src') ?? '')
    .filter(url => /^(?:https?:)?\/\//.test(url));
}

describe('app boot and web fonts', () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it('renders the app and asks no outside host for a font', async () => {
    document.body.innerHTML = '<div id="root"></div>';
    const appendChild = document.head.appendChild.bind(document.head);
    vi.spyOn(document.head, 'appendChild').mockImplementation(<T extends Node>(node: T): T => {
      if (node instanceof HTMLLinkElement) events.push(`link:${node.href}`);
      return appendChild(node);
    });

    await import('../main');
    await vi.waitFor(() => expect(render).toHaveBeenCalledTimes(1));

    // The fonts are declared in styles/reset.css and served from the app, so
    // the boot adds no stylesheet of its own and reaches no font host.
    expect(events).toEqual(['render']);
    expect(outsideRequests()).toEqual([]);
  });
});
