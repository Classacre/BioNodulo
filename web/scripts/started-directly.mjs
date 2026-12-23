import { realpathSync } from 'node:fs';
import { resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

/**
 * Whether Node was started with the script whose import.meta.url is `moduleUrl`,
 * rather than that script being imported. Both paths are resolved because a
 * checkout reached through a link gives argv[1] through the link, and a check
 * that then did nothing would pass.
 */
export function startedDirectly(moduleUrl) {
  if (!process.argv[1]) return false;
  const scriptPath = fileURLToPath(moduleUrl);
  try {
    return realpathSync.native(process.argv[1]) === realpathSync.native(scriptPath);
  } catch {
    return resolve(process.argv[1]) === scriptPath;
  }
}
