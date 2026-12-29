/**
 * Escape-then-format Markdown renderer for the assistant's answers and for
 * Markdown files in the file viewer.
 *
 * Why hand-rolled and not `marked`/`react-markdown`: the editor already ships
 * a lot of JavaScript, and the grammar the two need is small and fixed:
 *   - blocks: headings, paragraphs, bullet, numbered and task lists (nested),
 *     tables, quotes, rules, code fences
 *   - in a line: `code`, **bold**, *italics*, ~~struck out~~, [links](url)
 *
 * Security: the whole input is HTML-escaped before anything is made of it, and
 * markers are then replaced with tags this file writes. The result is mounted
 * through `dangerouslySetInnerHTML`, but no "<" and no quote of the input is in
 * it, so neither a tag nor an attribute can come from the text. Two rules keep
 * addresses harmless: only http(s) links become links, and a picture is never
 * loaded (that would tell a stranger's server who reads the file): its text
 * and its address stand there instead.
 */

const ESCAPE: Record<string, string> = {
  '&': '&amp;',
  '<': '&lt;',
  '>': '&gt;',
  '"': '&quot;',
  "'": '&#39;',
};

function escapeHtml(text: string): string {
  return text.replace(/[&<>"']/g, ch => ESCAPE[ch] ?? ch);
}

interface Options {
  /**
   * A file: lines that follow one another are one paragraph, and an indented
   * block is code. Without it, as for an answer of the assistant, each line
   * stands on its own.
   */
  document?: boolean;
}

/** Lists and quotes inside one another; deeper ones are written as text, so that no input can exhaust the stack. */
const MAX_DEPTH = 12;
/** An address or the text of a link longer than this is left as it is. */
const LINK = String.raw`\[([^[\]\n]{0,2000})\]\(\s{0,9}((?:[^()\s]|\([^()\s]{0,2000}\)){1,8000})(?:\s{1,9}(?:&quot;[^\n]{0,500}?&quot;|&#39;[^\n]{0,500}?&#39;))?\s{0,9}\)`;
const IMAGES = new RegExp(`!${LINK}`, 'g');
const LINKS = new RegExp(LINK, 'g');

// Finished pieces of a line are set aside under a number between these two
// characters, which are taken out of the input, so later rules leave them alone.
const OPEN = '\uE000';
const CLOSE = '\uE001';

/** `text` is escaped already. */
function renderInline(text: string): string {
  const done: string[] = [];
  const aside = (html: string) => `${OPEN}${done.push(html) - 1}${CLOSE}`;
  const emphasis = (part: string) => part
    .replace(/\*\*([^*\n]+)\*\*/g, '<strong>$1</strong>')
    .replace(/(^|[^*])\*([^*\s](?:[^*\n]*[^*\s])?)\*(?!\*)/g, '$1<em>$2</em>')
    // Around a part in italics.
    .replace(/\*\*([^*\n]+)\*\*/g, '<strong>$1</strong>')
    // Not inside a word: gene_name_1 is a name.
    .replace(/(^|[^\w])__([^_\s](?:[^\n]{0,500}?[^_\s])?)__(?!\w)/g, '$1<strong>$2</strong>')
    .replace(/(^|[^\w])_([^_\s](?:[^_\n]*[^_\s])?)_(?!\w)/g, '$1<em>$2</em>')
    .replace(/~~([^~\s](?:[^~\n]*[^~\s])?)~~/g, '<del>$1</del>');
  // A piece can hold an earlier one: a picture in a link, code in its text.
  const restore = (part: string): string => part.replace(new RegExp(`${OPEN}(\\d+)${CLOSE}`, 'g'), (_m, index) => restore(done[Number(index)]));
  const out = emphasis(text
    // Code first, so `` *foo* `` inside backticks is not made italic.
    .replace(/(^|[^`])``([^\n]{1,500}?)``(?!`)/g, (_m, before, code) => `${before}${aside(`<code class="md-inline-code">${code.trim()}</code>`)}`)
    .replace(/`([^`\n]+)`/g, (_m, code) => aside(`<code class="md-inline-code">${code}</code>`))
    .replace(/\\([!#$%()*+,\-./:;=?@[\\\]^_`{|}~]|&(?:amp|lt|gt|quot|#39);)/g, (_m, character) => aside(character))
    .replace(IMAGES, (whole, label, target) => {
      const url = restore(target);
      // Code or a picture in an address: its tags must not get into an attribute, so this is no link.
      if (url.includes('<')) return whole;
      return aside(`<span class="md-image">${label ? `${label} ` : ''}(${shortAddress(url)})</span>`);
    })
    .replace(LINKS, (whole, label, target) => {
      const url = restore(target);
      if (url.includes('<')) return whole;
      const words = emphasis(label);
      return aside(/^https?:\/\//i.test(url)
        ? `<a href="${url}" target="_blank" rel="noopener noreferrer">${words || url}</a>` : `${words} (${shortAddress(url)})`);
    }));
  return restore(out);
}

/** An address that holds a whole picture (data:) is cut: nobody reads it. The cut never splits an escaped character. */
function shortAddress(url: string): string {
  return url.length > 200 ? `${url.slice(0, 120).replace(/&[^;]*$/, '')}…` : url;
}

// None of these goes through a line more than a few times, however the line is
// made: a file is a stranger's, and a page must not stand still over it.
const FENCE = /^( {0,3})(`{3,}|~{3,})[^`]*$/;
const HEADING = /^ {0,3}(#{1,6})[ \t](.*)$/;
const RULE = /^ {0,3}([-*_])(?:[ \t]*\1){2,}[ \t]*$/;
const QUOTE = /^ {0,3}&gt; ?/;
const ITEM = /^( *)([-*+]|\d{1,9}[.)])( +|$)(.*)$/;
const TABLE_LINE = /^ {0,3}\|?[ \t]*:?-+:?[ \t]*(?:\|[ \t]*:?-+:?[ \t]*)*\|?[ \t]*$/;

const indentOf = (line: string) => line.length - line.trimStart().length;

/** The cells of a table row; a bar behind a backslash belongs to its cell. */
function tableCells(line: string): string[] {
  const cells = line.trim().replace(/^\|/, '').replace(/\\\|/g, '\uE002').replace(/\|$/, '').split('|');
  return cells.map(cell => cell.replace(/\uE002/g, '|').trim());
}

function renderBlocks(lines: string[], options: Options, depth: number): string[] {
  const out: string[] = [];
  let paragraph: string[] = [];
  const endParagraph = () => {
    if (paragraph.length === 0) return;
    if (options.document) {
      // Two blanks or a backslash at the end of a line break it.
      const joined = paragraph.map((line, index) => (index === paragraph.length - 1 ? line.trim()
        : line.endsWith('  ') || line.endsWith('\\') ? `${line.replace(/\\$/, '').trim()}\uE003` : `${line.trim()} `)).join('');
      out.push(`<p class="md-para">${joined.split('\uE003').map(renderInline).join('<br>')}</p>`);
    } else for (const line of paragraph) out.push(`<p class="md-para">${renderInline(line)}</p>`);
    paragraph = [];
  };

  for (let at = 0; at < lines.length; at += 1) {
    const line = lines[at];
    if (line.trim() === '') {
      endParagraph();
      continue;
    }

    const fence = FENCE.exec(line);
    if (fence) {
      endParagraph();
      const code: string[] = [];
      for (at += 1; at < lines.length; at += 1) {
        const closing = lines[at].trim();
        if (closing.length >= fence[2].length && closing === fence[2][0].repeat(closing.length)) break;
        code.push(lines[at].slice(Math.min(fence[1].length, indentOf(lines[at]))));
      }
      out.push(`<pre class="md-fence"><code>${code.join('\n')}</code></pre>`);
      continue;
    }

    if (options.document && paragraph.length === 0 && /^ {4}/.test(line)) {
      const code: string[] = [];
      for (; at < lines.length && (/^ {4}/.test(lines[at]) || lines[at].trim() === ''); at += 1) code.push(lines[at].slice(4));
      at -= 1;
      out.push(`<pre class="md-fence"><code>${code.join('\n').trimEnd()}</code></pre>`);
      continue;
    }

    // A line under a line of text can make it a heading.
    if (paragraph.length === 1 && options.document && /^ {0,3}(?:=+|-+)\s*$/.test(line)) {
      const level = line.trim().startsWith('=') ? 3 : 4;
      out.push(`<h${level} class="md-heading">${renderInline(paragraph[0].trim())}</h${level}>`);
      paragraph = [];
      continue;
    }
    if (RULE.test(line)) {
      endParagraph();
      out.push('<hr class="md-rule">');
      continue;
    }

    const heading = HEADING.exec(line);
    const title = heading?.[2].trim().replace(/(?:^| )#+$/, '').trim();
    if (heading && title) {
      endParagraph();
      // The window has headings of its own above these.
      const level = Math.min(6, heading[1].length + 2);
      out.push(`<h${level} class="md-heading">${renderInline(title)}</h${level}>`);
      continue;
    }

    if (QUOTE.test(line) && depth < MAX_DEPTH) {
      endParagraph();
      const quoted: string[] = [];
      for (; at < lines.length && QUOTE.test(lines[at]); at += 1) quoted.push(lines[at].replace(QUOTE, ''));
      at -= 1;
      out.push(`<blockquote class="md-quote">${renderBlocks(quoted, options, depth + 1).join('\n')}</blockquote>`);
      continue;
    }

    if (line.includes('|') && at + 1 < lines.length && TABLE_LINE.test(lines[at + 1])) {
      const names = tableCells(line);
      const marks = tableCells(lines[at + 1]);
      if (names.length === marks.length) {
        endParagraph();
        const sides = marks.map(mark => (/^:.*:$/.test(mark) ? ' class="md-center"' : mark.endsWith(':') ? ' class="md-right"' : ''));
        const rows: string[] = [];
        for (at += 2; at < lines.length && lines[at].includes('|') && lines[at].trim(); at += 1) {
          const cells = tableCells(lines[at]);
          rows.push(`<tr>${sides.map((side, column) => `<td${side}>${renderInline(cells[column] ?? '')}</td>`).join('')}</tr>`);
        }
        at -= 1;
        out.push(`<div class="md-table"><table><thead><tr>${names.map((name, column) => `<th${sides[column]}>${renderInline(name)}</th>`).join('')}</tr></thead><tbody>${rows.join('')}</tbody></table></div>`);
        continue;
      }
    }

    const item = ITEM.exec(line);
    // Inside a paragraph of a file only a list that begins at 1 is one: "in\n1996. It was".
    if (item && depth < MAX_DEPTH && !(options.document && paragraph.length > 0 && /^\d/.test(item[2]) && parseInt(item[2], 10) !== 1)) {
      endParagraph();
      const [html, next] = renderList(lines, at, options, depth);
      out.push(html);
      at = next - 1;
      continue;
    }

    paragraph.push(line);
  }
  endParagraph();
  return out;
}

/** The list that begins at `at`, with everything in it, and the line behind it. */
function renderList(lines: string[], at: number, options: Options, depth: number): [string, number] {
  const first = ITEM.exec(lines[at])!;
  const ordered = /\d/.test(first[2]);
  const base = first[1].length;
  const items: string[] = [];
  let next = at;
  while (next < lines.length) {
    const item = ITEM.exec(lines[next]);
    // Two blanks further in is inside the item before, which the loop below has taken.
    if (!item || item[1].length > base + 1 || item[1].length < base || /\d/.test(item[2]) !== ordered || RULE.test(lines[next])) break;
    const inside = [item[4]];
    const deep = item[1].length + item[2].length + 1;
    for (next += 1; next < lines.length; next += 1) {
      const line = lines[next];
      if (line.trim() === '') {
        // An empty line ends the item unless what follows still stands inside it.
        let after = next + 1;
        while (after < lines.length && lines[after].trim() === '') after += 1;
        if (after >= lines.length || indentOf(lines[after]) < base + 2) break;
        inside.push('');
        next = after - 1;
        continue;
      }
      const indent = indentOf(line);
      if (indent >= base + 2) { inside.push(line.slice(Math.min(deep, indent))); continue; }
      // A line of a file that goes on at the edge, and is no block of its own.
      const goesOn = options.document && lines[next - 1].trim() !== '' && !ITEM.test(line) && !HEADING.test(line)
        && !FENCE.test(line) && !QUOTE.test(line) && !RULE.test(line);
      if (!goesOn) break;
      inside.push(line);
    }
    const task = /^\[([ xX])\]\s+/.exec(inside[0]);
    if (task) inside[0] = inside[0].slice(task[0].length);
    const box = task ? `<input type="checkbox" disabled${task[1] === ' ' ? '' : ' checked'}> ` : '';
    const blocks = renderBlocks(inside, options, depth + 1);
    // The words of an item stand in it as they are, not as a paragraph with room around it.
    if (blocks[0]?.startsWith('<p class="md-para">')) blocks[0] = blocks[0].slice('<p class="md-para">'.length, -'</p>'.length);
    items.push(`<li${task ? ' class="md-task"' : ''}>${box}${blocks.join('\n')}</li>`);
    // Items can stand apart; an empty line in front of anything else ends the list.
    let after = next;
    while (after < lines.length && lines[after].trim() === '') after += 1;
    if (after < lines.length && ITEM.test(lines[after])) next = after;
    else break;
  }
  const start = ordered ? parseInt(first[2], 10) : 1;
  const tag = ordered ? 'ol' : 'ul';
  return [`<${tag} class="md-list"${start === 1 ? '' : ` start="${start}"`}>${items.join('\n')}</${tag}>`, next];
}

export function renderMarkdownToHtml(input: string, options: Options = {}): string {
  if (!input) return '';
  const lines = escapeHtml(input.replace(/^\uFEFF/, '').replace(/[\uE000-\uE003]/g, '')).split(/\r\n|\r|\n/)
    // A tab at the start of a line is four blanks.
    .map(line => line.replace(/^[ \t]+/, blank => blank.replace(/\t/g, '    ')));
  return renderBlocks(lines, options, 0).join('\n');
}
