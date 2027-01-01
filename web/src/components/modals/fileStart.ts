// The start of a file, for the windows that show it. A file can be larger than
// the browser's memory, so only a part of it is asked for.

import { ApiError, apiRequest } from '../../api/client';
import { MAX_EDITED_BYTES } from '../../features/fileEditor/editable';
import { logError } from '../../state/logging';

/** How much of a file is read: a table of some hundred thousand rows. The engine sends no more of a cloud file (CLOUD_READ_MAX_BYTES). */
export const FILE_START_BYTES = 32 * 1024 * 1024;
/** The part that tells a text from anything else. */
const SNIFFED_BYTES = 8192;

export type FileStart =
  /** `cut`: the file goes on after `text`. `bytes`: the file itself, where it is small enough to be edited. */
  | { kind: 'text'; text: string; cut: boolean; bytes?: Uint8Array<ArrayBuffer> }
  | { kind: 'empty' | 'binary' | 'folder' | 'gone' | 'refused' | 'failed' };

/** What Excel saves as "Unicode text". */
const isUtf16 = (bytes: Uint8Array) => bytes[0] === 0xff && bytes[1] === 0xfe;

export type Charset = 'utf-8' | 'utf-16le' | 'windows-1252';

/** The bytes as text without a byte order mark, null when they are none. `cut`: they can break off inside a character. */
export function decodeText(bytes: Uint8Array, cut: boolean): { text: string; charset: Charset } | null {
  const read = (charset: Charset, options?: TextDecoderOptions) => ({ charset, text: new TextDecoder(charset, options).decode(bytes, { stream: cut && charset === 'utf-8' }) });
  if (isUtf16(bytes)) return read('utf-16le');
  if (bytes.includes(0)) return null;
  try {
    return read('utf-8', { fatal: true });
  } catch {
    // Spreadsheets on Windows still write tables in its older code page. A
    // packed or binary file has control characters that no text has.
    const controls = bytes.some(byte => byte < 32 && (byte < 9 || byte > 13));
    return controls ? null : read('windows-1252');
  }
}

/** The first bytes of an answer, `most` of them. What begins as no text is not read on, unless `whole` asks for it. */
export async function firstBytes(response: Response, whole = false, most = FILE_START_BYTES): Promise<{ bytes: Uint8Array<ArrayBuffer>; cut: boolean }> {
  const total = Number(/\/(\d+)$/.exec(response.headers.get('Content-Range') ?? '')?.[1] ?? NaN);
  const reader = response.body?.getReader();
  if (!reader) {
    const bytes = new Uint8Array(await response.arrayBuffer());
    return { bytes: bytes.subarray(0, most), cut: bytes.length > most || total > bytes.length };
  }
  const parts: Uint8Array[] = [];
  let length = 0;
  let cut = false;
  for (;;) {
    const { done, value } = await reader.read();
    if (done) { cut = total > length; break; }
    const part = value.subarray(0, most - length);
    parts.push(part);
    length += part.length;
    const noText = !whole && !isUtf16(parts[0]) && length - part.length < SNIFFED_BYTES && part.subarray(0, SNIFFED_BYTES).includes(0);
    // A server that knows no ranges sends the whole file.
    if (part.length < value.length || noText) {
      void reader.cancel();
      cut = true;
      break;
    }
  }
  const bytes = new Uint8Array(length);
  let at = 0;
  for (const part of parts) { bytes.set(part, at); at += part.length; }
  return { bytes, cut };
}

export function startOf({ bytes, cut }: { bytes: Uint8Array<ArrayBuffer>; cut: boolean }): FileStart {
  if (bytes.length === 0) return { kind: 'empty' };
  const read = decodeText(bytes, cut);
  return read ? { kind: 'text', text: read.text, cut, ...(!cut && bytes.length <= MAX_EDITED_BYTES && { bytes }) } : { kind: 'binary' };
}

export async function readFileStart(src: string, signal: AbortSignal): Promise<FileStart> {
  try {
    // Not through the browser's store: of a file that became longer since, it
    // hands out only as much as the older one had.
    return startOf(await firstBytes(await apiRequest(src, { headers: { Range: `bytes=0-${FILE_START_BYTES - 1}` }, signal, cache: 'no-store' })));
  } catch (error) {
    const status = error instanceof ApiError ? error.status : 0;
    // An empty file has no byte to give a part of.
    if (status === 416) return { kind: 'empty' };
    const kind = status === 415 ? 'folder' : status === 404 ? 'gone' : status === 403 ? 'refused' : 'failed';
    if (kind === 'failed' && !signal.aborted) logError('filePreview.read', error);
    return { kind };
  }
}
