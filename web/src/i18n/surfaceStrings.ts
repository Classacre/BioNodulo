import i18n from './index';

/**
 * Adds English strings of a surface that loads on first use to the start-up
 * strings of locales/en.ts. Each file in locales/en-surfaces/ calls it with its
 * part and is imported by the modules that show its strings, so the strings
 * come in the surface's own chunks and are registered before it first renders.
 * A part that cannot be fetched fails the surface's import with it.
 */
export function addSurfaceStrings<T extends object>(strings: T): T {
  // Deep: a group can have strings in en.ts too. Overwriting: a part that runs
  // again (a hot update in development) brings its edited strings; no key is in
  // two parts (npm run lint:i18n).
  i18n.addResourceBundle('en', 'translation', strings, true, true);
  return strings;
}
