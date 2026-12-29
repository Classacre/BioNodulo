import { onTestFinished } from 'vitest';

type StorageMethod = 'getItem' | 'setItem' | 'removeItem' | 'clear' | 'key';

/**
 * Replace localStorage, for the current test only, with one whose listed
 * methods throw (private browsing, quota, disabled storage). The other methods
 * keep working against the real jsdom storage.
 */
export function stubThrowingStorage(...methods: StorageMethod[]): Storage {
  const real = localStorage;
  const failing = methods.length ? methods : (['getItem', 'setItem', 'removeItem', 'clear', 'key'] as StorageMethod[]);
  const fail = () => { throw new DOMException('The operation is insecure.', 'SecurityError'); };
  const broken: Storage = {
    get length() { return real.length; },
    getItem: key => real.getItem(key),
    setItem: (key, value) => real.setItem(key, value),
    removeItem: key => real.removeItem(key),
    clear: () => real.clear(),
    key: index => real.key(index),
  };
  for (const method of failing) broken[method] = fail;
  const original = Object.getOwnPropertyDescriptor(globalThis, 'localStorage');
  Object.defineProperty(globalThis, 'localStorage', { value: broken, configurable: true, writable: true });
  onTestFinished(() => {
    if (original) Object.defineProperty(globalThis, 'localStorage', original);
    else delete (globalThis as { localStorage?: Storage }).localStorage;
  });
  return broken;
}
