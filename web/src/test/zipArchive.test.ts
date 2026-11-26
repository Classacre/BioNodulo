import { describe, expect, it } from 'vitest';
import { crc32, zipArchive } from '../utils/zipArchive';

const text = (value: string) => new TextEncoder().encode(value);

/** The files a ZIP reader finds through the archive's central directory. */
function readArchive(bytes: Uint8Array): { name: string; text: string; crc: number; flags: number }[] {
  const view = new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength);
  const end = bytes.length - 22;
  expect(view.getUint32(end, true)).toBe(0x06054b50);
  const count = view.getUint16(end + 10, true);
  let at = view.getUint32(end + 16, true);
  const files = [];
  for (let index = 0; index < count; index += 1) {
    expect(view.getUint32(at, true)).toBe(0x02014b50);
    const flags = view.getUint16(at + 8, true);
    const crc = view.getUint32(at + 16, true);
    const size = view.getUint32(at + 24, true);
    const nameLength = view.getUint16(at + 28, true);
    const local = view.getUint32(at + 42, true);
    const name = new TextDecoder().decode(bytes.subarray(at + 46, at + 46 + nameLength));
    expect(view.getUint32(local, true)).toBe(0x04034b50);
    expect(view.getUint32(local + 14, true)).toBe(crc);
    const dataAt = local + 30 + view.getUint16(local + 26, true) + view.getUint16(local + 28, true);
    const data = bytes.subarray(dataAt, dataAt + size);
    expect(crc32(data)).toBe(crc);
    files.push({ name, text: new TextDecoder().decode(data), crc, flags });
    at += 46 + nameLength;
  }
  return files;
}

describe('a ZIP of stored files', () => {
  it('computes the CRC-32 that ZIP readers check', () => {
    expect(crc32(new Uint8Array())).toBe(0);
    expect(crc32(text('hello'))).toBe(0x3610a686);
    expect(crc32(text('The quick brown fox jumps over the lazy dog'))).toBe(0x414fa339);
  });

  it('holds every file under its UTF-8 name with its bytes as they are', () => {
    const archive = zipArchive([
      { name: 'RNA-seq QC.json', data: text('{"name":"RNA-seq QC"}') },
      { name: 'Análisis (2).json', data: text('{}') },
      { name: 'empty.json', data: new Uint8Array() },
    ], new Date(2026, 10, 26, 14, 30, 10));
    const files = readArchive(archive);
    expect(files.map(file => [file.name, file.text])).toEqual([
      ['RNA-seq QC.json', '{"name":"RNA-seq QC"}'],
      ['Análisis (2).json', '{}'],
      ['empty.json', ''],
    ]);
    // Bit 11: the names are UTF-8.
    expect(files.every(file => file.flags === 0x0800)).toBe(true);
    const view = new DataView(archive.buffer);
    // 14:30:10 and 2026-11-26 in MS-DOS form.
    expect(view.getUint16(10, true)).toBe((14 << 11) | (30 << 5) | 5);
    expect(view.getUint16(12, true)).toBe(((2026 - 1980) << 9) | (11 << 5) | 26);
  });
});
