// The one Markdown renderer, for the assistant's answers and for files. Its
// result is mounted as HTML, so what it lets through is the point here.
import { describe, expect, it } from 'vitest';
import { renderMarkdownToHtml } from '../utils/markdown';

const page = (text: string, document = true) => {
  const root = globalThis.document.createElement('div');
  root.innerHTML = renderMarkdownToHtml(text, { document });
  return root;
};

describe('what gets through', () => {
  const HOSTILE = [
    '<script>alert(1)</script>',
    '<img src=x onerror=alert(1)>',
    '`<img src=x onerror=alert(1)>`',
    '```\n</code></pre><script>alert(1)</script>\n```',
    '```"><script>alert(1)</script>\nx\n```',
    '[x](javascript:alert(1))',
    '[x](JaVaScRiPt:alert(1))',
    '[x](&#106;avascript:alert(1))',
    '[x](data:text/html;base64,PHNjcmlwdD4=)',
    '[x](vbscript:x)',
    '[x](//evil.example/a)',
    '[x](https://a.example/"onmouseover="alert(1))',
    '[x](https://a.example/ "t" onmouseover="alert(1)")',
    '[<img src=x onerror=alert(1)>](https://a.example)',
    '![x](https://evil.example/p.png)',
    '![x" onerror="alert(1)](https://evil.example/p.png)',
    '![x](data:image/svg+xml;base64,PHN2Zz4=)',
    '[![x](https://evil.example/p.png)](javascript:alert(1))',
    '| <img src=x onerror=alert(1)> | b |\n|---|---|\n| [x](javascript:alert(1)) | <script>1</script> |',
    '| a |\n|:-:" onclick="alert(1)|\n| b |',
    '> <iframe src=https://evil.example></iframe>',
    '- [x] <input autofocus onfocus=alert(1)>\n  - <svg onload=alert(1)>',
    '# <style>@import "https://evil.example"</style>',
    '~~<b onclick=alert(1)>~~ **<i onclick=alert(1)>** _<u onclick=alert(1)>_',
    '\uE0000\uE001 \uE0005\uE001 `a` \uE0000\uE001',
    '\\<script>alert(1)\\</script>',
    '<a href="javascript:alert(1)">x</a>',
    // Code or a picture inside an address.
    '[x](https://a.b/`c`)',
    '[x](https://a.b/``onmouseover=alert(1)``z)',
    '[x](https://a.b/![y](z))',
    '![x](https://a.b/`c`)',
  ];
  // Everything the renderer may write, and the attributes with their only values.
  const ALLOWED: Record<string, RegExp> = {
    class: /^(?:md-[a-z-]+)$/, href: /^https?:\/\//, target: /^_blank$/, rel: /^noopener noreferrer$/, type: /^checkbox$/, disabled: /^$/, checked: /^$/, start: /^\d+$/,
  };
  const TAGS = new Set('P H3 H4 H5 H6 UL OL LI PRE CODE STRONG EM DEL A SPAN HR BLOCKQUOTE DIV TABLE THEAD TBODY TR TH TD INPUT BR'.split(' '));

  it.each(HOSTILE.flatMap(text => [[text, true], [text, false]] as const))('%j is only text (file: %s)', (text, document) => {
    for (const element of page(text, document).querySelectorAll('*')) {
      expect(TAGS).toContain(element.tagName);
      if (element.tagName === 'INPUT') expect(element.getAttribute('type')).toBe('checkbox');
      for (const { name, value } of element.attributes) {
        expect(Object.keys(ALLOWED)).toContain(name);
        expect(value).toMatch(ALLOWED[name]);
      }
    }
  });

  it('gives the text and the address of a picture instead of loading it', () => {
    const root = page('![A plot](https://a.example/p.png) and [![Badge](https://b.example/x.svg)](https://b.example/run)');
    expect(root.textContent).toBe('A plot (https://a.example/p.png) and Badge (https://b.example/x.svg)');
    expect(root.querySelector('a')).toHaveAttribute('href', 'https://b.example/run');
    expect(page(`![x](data:image/png;base64,${'A'.repeat(5000)})`).textContent!.length).toBeLessThan(200);
  });

  it.each([
    ['*a ', 1], ['**a ', 1], ['__a ', 1], ['[', 1], ['[x](a', 1], ['`` a ', 1], ['~~a ', 1], ['> ', 1], ['- ', 1], ['|', 1], ['\\', 1], ['> - ', 1],
  ])('is done at once with a line of nothing but %j', text => {
    const begun = performance.now();
    renderMarkdownToHtml(text.repeat(60_000), { document: true });
    // A rule that starts over at every letter takes minutes here.
    expect(performance.now() - begun).toBeLessThan(5000);
  });
});

describe('a Markdown file', () => {
  it('nests lists of both kinds, with paragraphs, code and tasks in them', () => {
    const root = page('1. one\n   - in **one**\n     - deeper\n   - in one too\n\n   A paragraph.\n\n   ```sh\n   run  --all\n   ```\n2. two\n\n- [ ] open\n- [x] done\n');
    const [numbered, tasks] = root.children;
    expect([...numbered.children].map(item => item.firstChild?.textContent)).toEqual(['one\n', 'two']);
    expect(numbered.querySelectorAll('li > ul > li')).toHaveLength(3);
    expect(numbered.querySelector('ul ul')?.textContent).toBe('deeper');
    expect(numbered.querySelector('p')?.textContent).toBe('A paragraph.');
    expect(numbered.querySelector('pre')?.textContent).toBe('run  --all');
    expect([...tasks.querySelectorAll('input')].map(box => [box.checked, box.disabled])).toEqual([[false, true], [true, true]]);
  });

  it('draws tables with their sides, a bar in a cell and rows of any length', () => {
    const root = page('Counts:\n| gene | n | note |\n|:--|--:|:-:|\n| `a_b` | 1 | x \\| y |\n| MYC |\n\nafter');
    expect([...root.querySelectorAll('th')].map(cell => [cell.textContent, cell.className])).toEqual([['gene', ''], ['n', 'md-right'], ['note', 'md-center']]);
    expect([...root.querySelectorAll('tbody tr')].map(row => [...row.children].map(cell => cell.textContent))).toEqual([['a_b', '1', 'x | y'], ['MYC', '', '']]);
    expect(root.lastElementChild?.textContent).toBe('after');
    // A bar in a sentence makes no table.
    expect(page('a | b\nc | d').querySelector('table')).toBeNull();
  });

  it('has quotes, rules, struck out text, headings of both kinds and indented code', () => {
    const root = page('Title\n=====\n\n###### Six ##\n\n> said\n> > again\n\n***\n\n~~old~~\n\n    x <- 1\n');
    expect(root.querySelector('h3')?.textContent).toBe('Title');
    expect(root.querySelector('h6')?.textContent).toBe('Six');
    expect(root.querySelector('blockquote blockquote')?.textContent).toBe('again');
    expect(root.querySelector('hr')).not.toBeNull();
    expect(root.querySelector('del')?.textContent).toBe('old');
    expect(root.querySelector('pre')?.textContent).toBe('x <- 1');
  });

  it('joins the lines of a paragraph, and breaks where two blanks ask for it', () => {
    const root = page('one\ntwo  \nthree\nin\n1996. It was\n');
    expect(root.children).toHaveLength(1);
    expect(root.innerHTML).toBe('<p class="md-para">one two<br>three in 1996. It was</p>');
  });

  it('leaves names and addresses with underscores alone', () => {
    const root = page('my_gene_name and _this_ [data](https://a.example/a_b_c?x=1&y=2 "title") `a<b && c`');
    expect(root.textContent).toBe('my_gene_name and this data a<b && c');
    expect(root.querySelectorAll('em')).toHaveLength(1);
    expect(root.querySelector('a')?.getAttribute('href')).toBe('https://a.example/a_b_c?x=1&y=2');
    expect(page('[x](https://a.b/c\\_d)').querySelector('a')?.getAttribute('href')).toBe('https://a.b/c_d');
  });
});

describe('an answer of the assistant', () => {
  it('looks as it did: each line for itself, headings, lists, code and links', () => {
    expect(renderMarkdownToHtml('Hi **there**\nnext *line*\n\n# One\n- a\n- b\n\n1. c\n2. d\n\n```py\nx=1\n```\n[site](https://a.example)')).toBe([
      '<p class="md-para">Hi <strong>there</strong></p>', '<p class="md-para">next <em>line</em></p>', '<h3 class="md-heading">One</h3>',
      '<ul class="md-list"><li>a</li>', '<li>b</li></ul>', '<ol class="md-list"><li>c</li>', '<li>d</li></ol>',
      '<pre class="md-fence"><code>x=1</code></pre>', '<p class="md-para"><a href="https://a.example" target="_blank" rel="noopener noreferrer">site</a></p>',
    ].join('\n'));
    expect(renderMarkdownToHtml('')).toBe('');
  });

  it('goes on counting after a paragraph in between, and shows code that is still being written', () => {
    expect(page('1. a\n\nbetween\n\n2. b', false).querySelectorAll('ol')[1]).toHaveAttribute('start', '2');
    expect(page('```py\nx=1', false).querySelector('pre')?.textContent).toBe('x=1');
  });
});
