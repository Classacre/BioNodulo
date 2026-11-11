import { afterEach, describe, expect, it, vi } from 'vitest';

const events = vi.hoisted(() => [] as string[]);
const render = vi.hoisted(() => vi.fn(() => { events.push('render'); }));

vi.mock('react-dom/client', () => ({ createRoot: vi.fn(() => ({ render })) }));
vi.mock('../App', () => ({ default: () => null }));
vi.mock('../state/bootLoader', () => ({ bootProgress: vi.fn() }));

function fontLink(): HTMLLinkElement | null {
  return document.head.querySelector<HTMLLinkElement>('link[rel="stylesheet"][href^="https://fonts.googleapis.com/"]');
}

describe('app boot and web fonts', () => {
  afterEach(() => {
    fontLink()?.remove();
    vi.restoreAllMocks();
  });

  it('renders the app first and still boots when the font request fails', async () => {
    document.body.innerHTML = '<div id="root"></div>';
    const appendChild = document.head.appendChild.bind(document.head);
    vi.spyOn(document.head, 'appendChild').mockImplementation(<T extends Node>(node: T): T => {
      if (node instanceof HTMLLinkElement) events.push('font-link');
      return appendChild(node);
    });

    await import('../main');
    await vi.waitFor(() => expect(fontLink()).not.toBeNull());

    // The font stylesheet is requested only after the first render is
    // scheduled, so it can never hold back first paint.
    expect(events).toEqual(['render', 'font-link']);
    expect(fontLink()?.href).toContain('display=swap');

    fontLink()?.dispatchEvent(new Event('error'));
    expect(render).toHaveBeenCalledTimes(1);
  });
});
