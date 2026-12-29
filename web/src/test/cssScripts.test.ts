import { describe, expect, it } from 'vitest';
import { diff, entries, specificity } from '../../scripts/css-diff.mjs';
import { findUnused, paletteProperties, readScript, selectorClasses } from '../../scripts/find-unused-css.mjs';

describe('find-unused-css', () => {
  const run = (css: string, code: string, extra: Partial<Parameters<typeof findUnused>[0]> = {}) => findUnused({
    stylesheets: [{ file: 'a.css', css }],
    scripts: [{ file: 'a.tsx', code }],
    ...extra,
  });

  it('reports a class no script names and keeps one a script names', () => {
    expect(run('.used { color: red; }\n.gone { color: red; }', 'export const A = () => <div className="used" />;'))
      .toEqual(['a.css:2: unused class .gone']);
  });

  it('counts a class built around a substitution or joined to a value', () => {
    const code = [
      'const a = `node-status-${s}`;',
      'const b = `${base}--open`;',
      "const c = 'run-tone-' + tone;",
    ].join('\n');
    const css = '.node-status-error {}\n.card--open {}\n.run-tone-ok {}\n.node-other {}';
    expect(run(css, code)).toEqual(['a.css:4: unused class .node-other']);
  });

  it('does not take an id, key or aria template for a class', () => {
    const code = 'const x = <div id={`${id}-panel`} key={`queue-${m}`} aria-controls={`${id}-list`} />;';
    expect(run('.queue-panel {}\n.side-panel {}\n.x-list {}', code)).toHaveLength(3);
  });

  it('ignores classes inside :not() and attribute values', () => {
    expect(selectorClasses('.a:not(.b) [data-x=".c"] > .d')).toEqual(new Set(['a', 'd']));
    expect(run('.a:not(.never) { color: red; }', 'const a = "a";')).toEqual([]);
  });

  it('honours the allowlist', () => {
    const css = '.react-flow__node {}\n.selectable {}';
    expect(run(css, '', { allowlist: { classPrefixes: { 'react-flow__': 'vendor' }, classes: { selectable: 'vendor' } } }))
      .toEqual([]);
  });

  it('reports keyframes no animation names', () => {
    const css = '@keyframes used { to { opacity: 1; } }\n@keyframes gone { to { opacity: 1; } }\n.a { animation: used 1s; }';
    expect(run(css, 'const a = "a";')).toEqual(['a.css:2: unused keyframes gone']);
    expect(run('@keyframes inline { to { opacity: 1; } }', "const s = { animation: 'inline 1s' };")).toEqual([]);
  });

  it('reports a var() whose property nothing defines, even with a fallback', () => {
    const css = ':root { --accent: teal; }\n.a { color: var(--accent); background: var(--panel, #fff); }';
    expect(run(css, 'const a = "a";')).toEqual(['a.css:2: undefined custom property --panel']);
  });

  it('counts runtime palette tokens, properties set from scripts and vendor hooks as defined', () => {
    const css = '.a { color: var(--text-muted); border-color: var(--port-color); fill: var(--canvas-chrome-left); }\n'
      + '.b { background: var(--xy-node-background-color, var(--xy-node-background-color-default)); }';
    const code = "const s = { '--port-color': c }; el.style.setProperty(`--canvas-chrome-${side}`, v); const t = 'var(--missing)'; const k = 'a b';";
    expect(run(css, code, {
      palette: new Set(['--text-muted']),
      vendorCss: ['.react-flow__node { background: var(--xy-node-background-color, var(--xy-node-background-color-default)); }'
        + ' .react-flow { --xy-node-background-color-default: #fff; }'],
    })).toEqual(['a.tsx:1: undefined custom property --missing']);
  });

  it('reads the palette token list and script literals', () => {
    expect(paletteProperties("export const ALL_PALETTE_TOKENS: PaletteToken[] = [\n  'canvas', 'text-muted',\n];"))
      .toEqual(new Set(['--canvas', '--text-muted']));
    const read = readScript("const a = `x-${b}-y`; const c = 'var(--z)';", 'a.ts');
    expect(read.patterns).toContainEqual({ prefix: 'x-', suffix: '-y' });
    expect([...read.varUses.keys()]).toEqual(['--z']);
  });
});

describe('css-diff', () => {
  it('compares rules per selector, whatever the grouping or formatting', () => {
    const before = '.a, .b { color: red; margin: 0 }\n@media (max-width: 10px) { .c { color: blue } }';
    const after = '.b{color:red;margin:0}\n.a {\n  color: red;\n  margin: 0;\n}\n@media (max-width:10px){.c{color:blue}}';
    expect(diff(before, after).removed).toEqual([]);
    expect(diff(before, after).added).toEqual([]);
  });

  it('lists rules found on one side only', () => {
    const result = diff('.a { color: red; }\n.b { color: red; }', '.a { color: red; }\n.c { color: red; }');
    expect(result.removed.map(entry => entry.selector)).toEqual(['.b']);
    expect(result.added.map(entry => entry.selector)).toEqual(['.c']);
  });

  it('flags a changed order only for rules that can meet', () => {
    const before = '.x.a { color: red; }\n.x.b { color: blue; }\n.y { margin: 0; }\n.z { padding: 0; }';
    const after = '.x.b { color: blue; }\n.x.a { color: red; }\n.z { padding: 0; }\n.y { margin: 0; }';
    const { reordered } = diff(before, after);
    expect(reordered.map(([first, second]) => [first.selector, second.selector])).toEqual([['.x.a', '.x.b']]);
    // Different specificity: order does not decide.
    expect(diff('.a .b { color: red; }\n.b { color: blue; }', '.b { color: blue; }\n.a .b { color: red; }').reordered).toEqual([]);
    // A longhand meets its shorthand.
    expect(diff('.a { border: 0; }\n.a { border-color: red; }', '.a { border-color: red; }\n.a { border: 0; }').reordered)
      .toHaveLength(1);
  });

  it('keeps keyframes whole and computes specificity', () => {
    const list = entries('@keyframes spin { to { transform: rotate(360deg); } }');
    expect(list).toHaveLength(1);
    expect(list[0].selector).toBe('@keyframes spin');
    expect(specificity('.a .b:hover > p::before')).toEqual([0, 3, 2]);
    expect(specificity(':where(.x) .y')).toEqual([0, 1, 0]);
  });
});
