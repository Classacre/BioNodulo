// Between the bytes of a file and the text a person edits. A file keeps the
// encoding and the byte order mark it came with.
import { decodeText, type Charset } from '../../components/modals/fileStart';

export interface OpenText {
  text: string;
  charset: Charset;
  /** The file begins with a byte order mark. */
  mark: boolean;
}

const UTF8_MARK = [0xef, 0xbb, 0xbf];

/** The bytes of the letters that the older code page of Windows writes above 127. */
let codePage: Map<string, number> | null = null;
function windowsByte(letter: string): number | undefined {
  if (letter < '\u0080') return letter.charCodeAt(0);
  codePage ??= new Map([...new TextDecoder('windows-1252').decode(Uint8Array.from({ length: 128 }, (_, at) => at + 128))].map((one, at) => [one, at + 128]));
  return codePage.get(letter);
}

/** The bytes of a text, or the first letter that its encoding cannot write. */
export function bytesOf({ text, charset, mark }: OpenText): Uint8Array<ArrayBuffer> | { missing: string } {
  if (charset === 'utf-8') {
    const bytes = new TextEncoder().encode(text);
    if (!mark) return bytes;
    const marked = new Uint8Array(bytes.length + UTF8_MARK.length);
    marked.set(UTF8_MARK);
    marked.set(bytes, UTF8_MARK.length);
    return marked;
  }
  if (charset === 'utf-16le') {
    const bytes = new Uint8Array(text.length * 2 + 2);
    const view = new DataView(bytes.buffer);
    view.setUint16(0, 0xfeff, true);
    for (let at = 0; at < text.length; at += 1) view.setUint16(at * 2 + 2, text.charCodeAt(at), true);
    return bytes;
  }
  const bytes = new Uint8Array(text.length);
  let at = 0;
  for (const letter of text) {
    const byte = windowsByte(letter);
    if (byte === undefined) return { missing: letter };
    bytes[at] = byte;
    at += 1;
  }
  return bytes;
}

export const sameBytes = (a: Uint8Array, b: Uint8Array): boolean => a.length === b.length && a.every((byte, at) => byte === b[at]);

/** A file as a text to edit; null when saving it unchanged would already change it, as with a broken character. */
export function openText(bytes: Uint8Array): OpenText | null {
  const read = decodeText(bytes, false);
  if (!read) return null;
  const open = { ...read, mark: read.charset === 'utf-16le' || UTF8_MARK.every((byte, at) => bytes[at] === byte) };
  const again = bytesOf(open);
  return 'missing' in again || !sameBytes(again, bytes) ? null : open;
}
