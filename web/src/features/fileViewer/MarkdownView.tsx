// A Markdown file as the page it describes. The renderer escapes the whole text
// before it makes anything of it, and loads no picture.
import { useMemo } from 'react';
import { renderMarkdownToHtml } from '../../utils/markdown';

/** Letters of a file that are laid out as a page: a page is drawn whole. */
export const MAX_PAGE_LETTERS = 1_000_000;

export default function MarkdownView({ name, text }: { name: string; text: string }) {
  const html = useMemo(() => renderMarkdownToHtml(text, { document: true }), [text]);
  return (
    <div className="file-page" role="region" aria-label={name} tabIndex={0}>
      <article className="file-page-text" dangerouslySetInnerHTML={{ __html: html }} />
    </div>
  );
}
