// The first rows or lines of a result on its step. Loaded with the first result
// that has some (NodePreview.tsx).
import { useTranslation } from 'react-i18next';
import { ApiError, apiRequest } from '../../api/client';
import type { ResultKind } from '../../features/runFeedback/resultKind';
import type { ResultRead } from '../../features/runFeedback/resultReads';
import { fileName } from '../../features/runFeedback/runResults';
import { readHeadPage, tableHead, textHead, type PreviewHead } from '../../utils/fileHead';
import { isHeadPage } from '../../utils/nodePreview';
import { decodeText, firstBytes } from '../modals/fileStart';
import '../../i18n/locales/en-surfaces/canvas';

/** What a step shows of its result: five rows, eight lines. A result can be large, so only its start is asked for. */
const SHOWN_ROWS = 5;
const SHOWN_LINES = 8;
export const HEAD_BYTES = 64 * 1024;

/** What a step shows of a file that begins with `text`; `cut`: the file goes on after it. */
export function headOf(text: string, cut: boolean, name: string, kind: ResultKind): ResultRead {
  if (isHeadPage(name)) {
    const head = readHeadPage(text, cut, SHOWN_ROWS, SHOWN_LINES);
    return head ? { head } : { page: true };
  }
  if (!text) return { empty: true };
  const table = kind === 'table' ? tableHead(text, cut, SHOWN_ROWS, name) : null;
  // The remarks at the top of a VCF can be longer than the part that is read.
  return { head: table?.table?.header.length ? table : textHead(text, cut, SHOWN_LINES) };
}

async function readHere(src: string, name: string, kind: ResultKind, signal: AbortSignal): Promise<ResultRead> {
  try {
    const answer = await apiRequest(src, { headers: { Range: `bytes=0-${HEAD_BYTES - 1}` }, signal, cache: 'no-store' });
    const { bytes, cut } = await firstBytes(answer, false, HEAD_BYTES);
    const start = decodeText(bytes, cut);
    return start ? headOf(start.text, cut, name, kind) : { nameOnly: true };
  } catch (error) {
    const status = error instanceof ApiError ? error.status : 0;
    // An empty file has no byte to give a part of.
    if (status === 416) return { empty: true };
    if (status === 415) return { nameOnly: true };
    throw error;
  }
}

/**
 * The start of a file of a run on this computer. `page` is the engine's page of
 * the first lines of one file of the step: it stands in where the app may not
 * read the file itself, if it is the page of this one.
 */
export async function readLocalStart(
  { src, path, kind, page }: { src: string; path: string; kind: ResultKind; page?: string }, signal: AbortSignal,
): Promise<ResultRead> {
  try {
    return await readHere(src, fileName(path), kind, signal);
  } catch (error) {
    if (!page || signal.aborted) throw error;
    const standIn = await readHere(page, 'head_preview.html', 'text', signal);
    if (standIn.head?.title !== fileName(path)) throw error;
    return standIn;
  }
}

/** "+20 more rows, +3 more columns", or nothing where the whole file is here. */
function useMore({ table, more, moreColumns }: PreviewHead): string {
  const { t } = useTranslation();
  const columns = moreColumns ? t('canvas.previewMoreColumns', { count: moreColumns }) : '';
  const rows = more === null ? t(table && columns ? 'canvas.previewRowsGoOn' : 'canvas.previewMore')
    : more > 0 ? t('canvas.previewMoreRows', { count: more }) : '';
  return [rows, columns].filter(Boolean).join(', ');
}

export function PreviewHeadView({ head }: { head: PreviewHead }) {
  const { table, lines } = head;
  const more = useMore(head);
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
      {more && <div className="bio-node-preview-footer">{more}</div>}
    </>
  );
}
