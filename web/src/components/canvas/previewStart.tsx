// The first rows or lines of a result on its step. Loaded with the first result
// that has some (NodePreview.tsx).
import { useTranslation } from 'react-i18next';
import { ApiError, apiGetText } from '../../api/client';
import { readHeadPage, tableHead, textHead, type PreviewHead } from '../../utils/fileHead';
import '../../i18n/locales/en-surfaces/canvas';

/** What a step shows of its result: five rows, eight lines. A result can be large, so only its start is asked for. */
const SHOWN_ROWS = 5;
const SHOWN_LINES = 8;
const HEAD_BYTES = 128 * 1024;

// Fetch-once cache: one in-flight/finished request per URL.
const startCache = new Map<string, Promise<string>>();

function fetchStart(src: string): Promise<string> {
  let pending = startCache.get(src);
  if (!pending) {
    pending = apiGetText(src, { headers: { Range: `bytes=0-${HEAD_BYTES - 1}` } }).catch((error: unknown) => {
      // An empty file has no byte to give a part of.
      if (error instanceof ApiError && error.status === 416) return '';
      // A failed fetch should not poison the cache forever: the next look asks again.
      startCache.delete(src);
      throw error;
    });
    startCache.set(src, pending);
  }
  return pending;
}

/** The start of a table or a text, or of the file one of the engine's own pages is made of; null for any other page. */
export async function readPreviewStart(src: string, kind: 'table' | 'text' | 'page'): Promise<PreviewHead | null> {
  const text = await fetchStart(src);
  if (kind === 'page') return readHeadPage(text, SHOWN_ROWS, SHOWN_LINES);
  const cut = new TextEncoder().encode(text).length >= HEAD_BYTES;
  return kind === 'table' ? tableHead(text, cut, SHOWN_ROWS) : textHead(text, cut, SHOWN_LINES);
}

export function PreviewHeadView({ head }: { head: PreviewHead }) {
  const { t } = useTranslation();
  const { table, lines, more } = head;
  if (table && table.header.length === 0 && table.rows.length === 0) return null;
  return (
    <>
      {table && (
        <div className="bio-node-preview-table-wrap nodrag nowheel">
          <table className="bio-node-preview-table">
            {table.header.length > 0 && <thead><tr>{table.header.map((cell, i) => <th key={i}>{cell}</th>)}</tr></thead>}
            <tbody>
              {table.rows.map((row, ri) => (
                <tr key={ri}>{row.map((cell, ci) => <td key={ci}>{cell}</td>)}</tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {lines && <pre className="bio-node-preview-text nodrag nowheel">{lines.join('\n')}</pre>}
      {more !== 0 && (
        <div className="bio-node-preview-footer">
          {more === null ? t('canvas.previewMore') : t('canvas.previewMoreRows', { count: more })}
        </div>
      )}
    </>
  );
}
