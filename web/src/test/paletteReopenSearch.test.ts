// A typo is forgiven in a node's name or id, not in its search aliases: an alias
// is found by its start or by one of its words. Typing "reopen" in the command
// palette once listed Add List Operations, whose alias "prepend" is one edit
// from "repen".
import { beforeAll, describe, expect, it } from 'vitest';
import rawMetadata from '../../../bionodulo/nodes/node_metadata.json';
import { normalizeObjectInfo } from '../hooks/data/useObjectInfo';
import { getNodeIndex } from '../features/nodeSearch/nodeIndex';
import { loadFuzzyMatcher } from '../features/nodeSearch/fuzzyMatcher';
import { MATCH_STAGE, searchNodes } from '../features/nodeSearch/searchNodes';
import en from '../i18n/locales/en';
import es from '../i18n/locales/es';
import type { NodeMetadata, ObjectInfo } from '../types';

const shipped = getNodeIndex(normalizeObjectInfo(rawMetadata));
const find = (query: string) => searchNodes(shipped, query);
const stageOf = (query: string, name: string) => find(query).find(match => match.meta.display_name === name)?.stage;

// The typo matcher loads on first use.
beforeAll(() => loadFuzzyMatcher());

function node(id: string, display_name: string, extra: Partial<NodeMetadata> = {}): NodeMetadata {
  return { id, display_name, category: 'utils', description: '', ...extra };
}
const catalogueOf = (...nodes: NodeMetadata[]): ObjectInfo => Object.fromEntries(nodes.map(meta => [meta.id, meta]));
const idsOf = (info: ObjectInfo, query: string) => searchNodes(getNodeIndex(info), query).map(match => match.meta.id);

describe('the shipped catalogue', () => {
  it('does not list List Operations for "reopen"', () => {
    expect(find('reopen').map(match => match.meta.display_name)).not.toContain('List Operations');
  });

  it('still finds List Operations by its alias, typed whole or from its start', () => {
    expect(stageOf('prepend', 'List Operations')).toBe(MATCH_STAGE.alias);
    expect([MATCH_STAGE.aliasPrefix, MATCH_STAGE.aliasWord]).toContain(stageOf('prepe', 'List Operations'));
  });

  it('still finds FastQC by two swapped letters, a missing letter and the start of its name', () => {
    expect(stageOf('fatsqc', 'FastQC')).toBe(MATCH_STAGE.fuzzy);
    expect(stageOf('fstqc', 'FastQC')).toBe(MATCH_STAGE.fuzzy);
    expect(stageOf('fastq', 'FastQC')).toBe(MATCH_STAGE.namePrefix);
  });
});

describe('a small catalogue', () => {
  const info = catalogueOf(
    node('list_ops', 'List Operations', { search_aliases: ['prepend'] }),
    node('reopen_thing', 'Reopen Thing'),
  );

  it('does not find an alias by a typo of it', () => {
    expect(idsOf(info, 'repen')).not.toContain('list_ops');
    expect(idsOf(info, 'reopen')).toEqual(['reopen_thing']);
  });

  it('finds an alias by its start and by the whole of it', () => {
    expect(idsOf(info, 'prepe')).toEqual(['list_ops']);
    expect(idsOf(info, 'prepend')).toEqual(['list_ops']);
  });

  it('finds a name by a typo of it', () => {
    expect(idsOf(info, 'reopn')).toEqual(['reopen_thing']);
  });
});

describe('the description of Reopen closed tab', () => {
  // The palette shows it on one line; a longer sentence is cut with an ellipsis.
  const MAX_LENGTH = 80;
  it('fits on a line and names the desktop key in both languages', () => {
    const english = en.commandPalette.commands.tabs.reopenClosedDescription;
    const spanish = es.commandPalette.commands.tabs.reopenClosedDescription;
    expect(english.length).toBeLessThanOrEqual(MAX_LENGTH);
    expect(spanish.length).toBeLessThanOrEqual(MAX_LENGTH);
    expect(english).toContain('Ctrl+Shift+T');
    expect(spanish).toContain('Ctrl+Mayús+T');
  });
});
