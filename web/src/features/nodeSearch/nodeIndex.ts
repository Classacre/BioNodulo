// The search index over a node catalogue: one entry per node with the text
// node search compares, prepared once per catalogue object. The Nodes panel,
// the command palette and the Tool Atlas all search through it.
import type Fuse from 'fuse.js';
import type { NodeMetadata, ObjectInfo } from '../../types';
import { isDeprecated } from '../../utils/toolKnowledgeGraph';
import { findNodeCategory } from '../../utils/nodeCategories';
import { fuzzyMatcher } from './fuzzyMatcher';

// Every builtin node carries this alias (BIONODULO_BUILTIN_ALIAS in
// bionodulo/nodes/builtin/_wrapped_tool_utils.py). It tells one node from
// another not at all, so it would put most of the catalogue on par with a
// real alias match for "bio" or "built".
const SHARED_ALIASES = new Set(['bionodulo builtin']);

export interface IndexedNode {
  meta: NodeMetadata;
  /** Lower-cased display name. */
  name: string;
  /** Offsets in `name` where a word starts: after a space, underscore, hyphen or other separator, or at a camel-case hump. */
  wordStarts: number[];
  /** The words of `name` that start at those offsets. */
  nameWords: string[];
  /** Lower-cased id. */
  id: string;
  /** Lower-cased aliases. */
  aliases: string[];
  /** The words of the aliases. */
  aliasWords: string[];
  /** The words of the display name and of the id, each sorted, so a query can name them in any order. */
  nameWordSet: string;
  idWordSet: string;
  /** What the category is called: its id with and without underscores, and its older spellings, lower-cased. */
  categoryNames: string[];
  deprecated: boolean;
  /** Lower-cased description, category and required tool names, for the last-resort match. */
  details: string;
  /** Name, id, aliases and details in one lower-cased text, for a query whose words are spread over them. */
  text: string;
}

export interface NodeIndex {
  /** In catalogue order: by category, then by display name. */
  nodes: IndexedNode[];
  /** Fuzzy matcher over display name and id, built on first use; null while its library is not there (fuzzyMatcher.ts). */
  fuzzy(): Fuse<IndexedNode> | null;
}

const isWordChar = (char: string) => /[\p{L}\p{N}]/u.test(char);
const isUpper = (char: string) => char !== char.toLowerCase() && char === char.toUpperCase();
const isLower = (char: string) => char !== char.toUpperCase() && char === char.toLowerCase();
const isDigit = (char: string) => /\p{N}/u.test(char);

/**
 * Where the words of a name start. "FastQC" has words at 0 and 4, "BWA-MEM2"
 * at 0, 4 and 7, "HTMLParser" at 0 and 4.
 */
export function wordStartOffsets(text: string): number[] {
  const starts: number[] = [];
  for (let index = 0; index < text.length; index += 1) {
    const char = text[index];
    if (!isWordChar(char)) continue;
    const prev = index > 0 ? text[index - 1] : '';
    const next = index + 1 < text.length ? text[index + 1] : '';
    if (
      !prev || !isWordChar(prev)
      || (isLower(prev) && isUpper(char))
      || (isUpper(prev) && isUpper(char) && isLower(next))
      || (isDigit(prev) !== isDigit(char))
    ) starts.push(index);
  }
  return starts;
}

export function splitWords(text: string): string[] {
  return text.split(/[^\p{L}\p{N}]+/u).filter(Boolean);
}

/** The words of a lower-cased text, sorted and joined: equal for two texts with the same words in any order. */
export function wordSet(text: string): string {
  return splitWords(text).sort().join(' ');
}

function categoryNames(category: string): string[] {
  if (!category) return [];
  const known = findNodeCategory(category);
  const names = [category, ...(known ? [known.id, ...known.aliases] : [])].map(name => normalizeQuery(name));
  return [...new Set(names.flatMap(name => [name, name.replace(/_/g, ' ')]))];
}

/** Lower-cased, trimmed, with runs of white space folded to one space. */
export function normalizeQuery(query: string): string {
  return query.trim().toLowerCase().replace(/\s+/g, ' ');
}

/** Index entry for one node; also used to rank things that only have a name (commands). */
export function indexNode(meta: NodeMetadata): IndexedNode {
  const name = meta.display_name.toLowerCase();
  // Offsets are taken on the display name so they also index the lower-cased
  // copy; a name whose length changes when lower-cased gets no word starts
  // beyond the first, which only costs it stage 2 matches.
  const wordStarts = name.length === meta.display_name.length ? wordStartOffsets(meta.display_name) : [0];
  const aliases = (meta.search_aliases ?? [])
    .map(alias => normalizeQuery(String(alias)))
    .filter(alias => alias && !SHARED_ALIASES.has(alias));
  const category = meta.category ?? '';
  const details = [meta.description ?? '', category, category.replace(/_/g, ' '), ...(meta.requires_external_tools ?? [])]
    .join('\n').toLowerCase();
  const id = meta.id.toLowerCase();
  return {
    meta,
    name,
    wordStarts,
    nameWords: wordStarts.map((start, index) => splitWords(name.slice(start, wordStarts[index + 1]))[0] ?? ''),
    id,
    aliases,
    aliasWords: [...new Set(aliases.flatMap(splitWords))],
    nameWordSet: wordSet(name),
    idWordSet: wordSet(id),
    categoryNames: categoryNames(category),
    deprecated: isDeprecated(meta),
    details,
    text: [name, id, ...aliases, details].join('\n'),
  };
}

function compareCatalogue(a: NodeMetadata, b: NodeMetadata): number {
  return (a.category || 'Other').localeCompare(b.category || 'Other') || a.display_name.localeCompare(b.display_name);
}

const indexes = new WeakMap<ObjectInfo, NodeIndex>();

/** The index of a catalogue, built once per catalogue object and shared by every caller. */
export function getNodeIndex(objectInfo: ObjectInfo): NodeIndex {
  const cached = indexes.get(objectInfo);
  if (cached) return cached;
  const nodes = Object.values(objectInfo).sort(compareCatalogue).map(indexNode);
  let fuse: Fuse<IndexedNode> | null = null;
  const index: NodeIndex = {
    nodes,
    fuzzy: () => {
      const Matcher = fuzzyMatcher();
      if (!Matcher) return null;
      // Names and ids only: a fuzzy hit in a long description is noise, and an
      // alias is found by its start or one of its words, not by a typo (the
      // alias 'prepend' is one edit from 'repen').
      // Without ignoreLocation, a match must sit near the start of the field.
      // Two swapped letters cost two edits here; search handles them itself.
      fuse ??= new Matcher(nodes, {
        includeScore: true,
        includeMatches: true,
        minMatchCharLength: 2,
        threshold: 0.3,
        keys: ['name', 'id'],
      });
      return fuse;
    },
  };
  indexes.set(objectInfo, index);
  return index;
}
