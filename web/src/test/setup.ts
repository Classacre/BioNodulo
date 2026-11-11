// Vitest setup — runs before every test file.
import '@testing-library/jest-dom/vitest';
import { afterEach } from 'vitest';

// jsdom lacks ResizeObserver, which @xyflow/react (React Flow) and the canvas
// host use to track element size. Provide a no-op polyfill so components that
// observe size render without throwing under the test DOM.
if (typeof globalThis.ResizeObserver === 'undefined') {
  class ResizeObserverStub {
    observe(): void {}
    unobserve(): void {}
    disconnect(): void {}
  }
  globalThis.ResizeObserver = ResizeObserverStub as unknown as typeof ResizeObserver;
}

// React Flow reads DOMMatrixReadOnly when applying viewport transforms; jsdom
// does not implement it. A minimal stub covering the properties React Flow
// reads keeps pane transforms from throwing.
if (typeof globalThis.DOMMatrixReadOnly === 'undefined') {
  class DOMMatrixReadOnlyStub {
    m22 = 1;
    constructor(transform?: string) {
      const match = transform?.match(/matrix\(([^)]+)\)/);
      if (match) {
        const parts = match[1].split(',').map(Number);
        if (parts.length === 6) this.m22 = parts[3];
      }
    }
  }
  globalThis.DOMMatrixReadOnly = DOMMatrixReadOnlyStub as unknown as typeof DOMMatrixReadOnly;
}

// Every file shares jsdom's real Web Storage, so state written by one test must
// not reach the next. The language is reset through the i18next instance rather
// than ../i18n: several files mock react-i18next, which ../i18n imports, and
// files that never touch i18n should not load the locales.
afterEach(async () => {
  localStorage.clear();
  sessionStorage.clear();
  const { default: i18next } = await import('i18next');
  if (i18next.isInitialized && i18next.language !== 'en') await i18next.changeLanguage('en');
});
