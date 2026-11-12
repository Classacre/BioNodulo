// The search index over a node catalogue: one entry per node with the text
// node search compares, prepared once per catalogue object. The Nodes panel,
// the command palette and the Tool Atlas all search through it.
import Fuse from 'fuse.js';
import type { NodeMetadata, ObjectInfo } from '../../types';
import { isDeprecated } from '../../utils/toolKnowledgeGraph';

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
  /** Lower-cased id. */
  id: string;
  /** Lower-cased aliases. */
  aliases: string[];
  /** The words of the aliases. */
  aliasWords: string[];
  deprecated: boolean;
  /** Lower-cased description, category and required tool names, for the last-resort match. */
  details: string;
}

export interface NodeIndex {
  /** In catalogue order: by category, then by display name. */
  nodes: IndexedNode[];
  /** Fuzzy matcher over display name, id and aliases, built on first use. */
  fuzzy(): Fuse<IndexedNode>;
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

function splitWords(text: string): string[] {
  return text.split(/[^\p{L}\p{N}]+/u).filter(Boolean);
}

/** Lower-cased, trimmed, with runs of white space folded to one space. */
export function normalizeQuery(query: string): string {
  return query.trim().toLowerCase().replace(/\s+/g, ' ');
}

/** Index entry for one node; also used to rank things that only have a name (commands). */
export function indexNode(meta: NodeMetadata): IndexedNode {
  const name = meta.display_name.toLowerCase();
  const aliases = (meta.search_aliases ?? [])
    .map(alias => normalizeQuery(String(alias)))
    .filter(alias => alias && !SHARED_ALIASES.has(alias));
  const category = meta.category ?? '';
  return {
    meta,
    name,
    // Offsets are taken on the display name so they also index the lower-cased
    // copy; a name whose length changes when lower-cased gets no word starts
    // beyond the first, which only costs it stage 2 matches.
    wordStarts: name.length === meta.display_name.length ? wordStartOffsets(meta.display_name) : [0],
    id: meta.id.toLowerCase(),
    aliases,
    aliasWords: [...new Set(aliases.flatMap(splitWords))],
    deprecated: isDeprecated(meta),
    details: [meta.description ?? '', category, category.replace(/_/g, ' '), ...(meta.requires_external_tools ?? [])]
      .join('\n').toLowerCase(),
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
      // Names, ids and aliases only: a fuzzy hit in a long description is noise.
      // Without ignoreLocation, a match must sit near the start of the field.
      fuse ??= new Fuse(nodes, {
        includeScore: true,
        includeMatches: true,
        minMatchCharLength: 2,
        threshold: 0.3,
        keys: ['name', 'id', 'aliases'],
      });
      return fuse;
    },
  };
  indexes.set(objectInfo, index);
  return index;
}
