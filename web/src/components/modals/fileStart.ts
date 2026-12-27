// The start of a file that a run made, for the window that shows it. A result
// can be larger than the browser's memory, so only a part of it is asked for.

import { ApiError, apiRequest } from '../../api/client';

/** How much of a file is read. */
export const FILE_START_BYTES = 512 * 1024;

export type FileStart =
  /** `cut`: the file goes on after `text`. */
  | { kind: 'text'; text: string; cut: boolean }
  | { kind: 'empty' | 'binary' | 'folder' | 'gone' | 'refused' | 'failed' };

/** The bytes as text, null when they are none. `cut`: they can break off inside a character. */
export function decodeText(bytes: Uint8Array, cut: boolean): string | null {
  // What Excel saves as "Unicode text".
  if (bytes[0] === 0xff && bytes[1] === 0xfe) return new TextDecoder('utf-16le').decode(bytes);
  if (bytes.includes(0)) return null;
  try {
    return new TextDecoder('utf-8', { fatal: true }).decode(bytes, { stream: cut });
  } catch {
    // Spreadsheets on Windows still write tables in its older code page. A
    // packed or binary file has control characters that no text has.
    const controls = bytes.some(byte => byte < 32 && (byte < 9 || byte > 13));
    return controls ? null : new TextDecoder('windows-1252').decode(bytes);
  }
}

async function firstBytes(response: Response): Promise<{ bytes: Uint8Array; cut: boolean }> {
  const total = Number(/\/(\d+)$/.exec(response.headers.get('Content-Range') ?? '')?.[1] ?? NaN);
  const reader = response.body?.getReader();
  if (!reader) {
    const bytes = new Uint8Array(await response.arrayBuffer());
    return { bytes: bytes.subarray(0, FILE_START_BYTES), cut: bytes.length > FILE_START_BYTES || total > bytes.length };
  }
  const bytes = new Uint8Array(FILE_START_BYTES);
  let length = 0;
  for (;;) {
    const { done, value } = await reader.read();
    if (done) return { bytes: bytes.subarray(0, length), cut: total > length };
    const part = value.subarray(0, FILE_START_BYTES - length);
    bytes.set(part, length);
    length += part.length;
    // A server that knows no ranges sends the whole file.
    if (part.length < value.length) {
      void reader.cancel();
      return { bytes, cut: true };
    }
  }
}

export async function readFileStart(src: string, signal: AbortSignal): Promise<FileStart> {
  try {
    const response = await apiRequest(src, { headers: { Range: `bytes=0-${FILE_START_BYTES - 1}` }, signal });
    const { bytes, cut } = await firstBytes(response);
    if (bytes.length === 0) return { kind: 'empty' };
    const text = decodeText(bytes, cut);
    return text === null ? { kind: 'binary' } : { kind: 'text', text, cut };
  } catch (error) {
    const status = error instanceof ApiError ? error.status : 0;
    // An empty file has no byte to give a part of.
    if (status === 416) return { kind: 'empty' };
    return { kind: status === 415 ? 'folder' : status === 404 ? 'gone' : status === 403 ? 'refused' : 'failed' };
  }
}
