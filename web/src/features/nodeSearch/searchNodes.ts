// Node search: one staged ranking for every place a user looks for a node.
// The stage is the first sort key, so a better kind of match always comes
// first, whatever the scores inside each stage say. In order:
//   - the name: the query is the name, starts it, starts one of its words,
//     or (several words) each word starts a word of it, so a name holding
//     every query word beats any alias;
//   - an alias that is the query; the category the query names; an alias that
//     starts with the query; a word of an alias; each query word starting a
//     word of the name or of an alias;
//   - the query inside the name;
//   - (several words) every word found in the node's text, at least one of
//     them in its name or aliases;
//   - a fuzzy match on the name or id, for typos (an alias is forgiven only a
//     swap of two neighbouring letters); a typo other than such a swap is found
//     once the matching library has arrived (fuzzyMatcher.ts);
//   - the description, category or a tool name holding the whole query, and
//     last holding each of its words.
// In a query of several words, "load", "open", "import", "read" and "input"
// stand for one another when they are matched against names and aliases.
import type { NodeMetadata } from '../../types';
import { typesCompatible } from '../../utils/typeCompat';
import { indexNode, normalizeQuery, wordSet, type IndexedNode, type NodeIndex } from './nodeIndex';

/** How a node matched, best first. */
export const MATCH_STAGE = {
  /** The query is the display name or the id (ignoring case, spaces, underscores and the order of its words). */
  exact: 0,
  /** The display name starts with the query. */
  namePrefix: 1,
  /** A word of the display name starts with the query. */
  wordPrefix: 2,
  /** Every word of a multi-word query starts a word of the display name. */
  allWordsName: 3,
  /** An alias is the query. */
  alias: 4,
  /** The query names the node's category (all of it, or its start from three letters on). */
  category: 5,
  /** An alias starts with the query. */
  aliasPrefix: 6,
  /** A word of an alias starts with the query. */
  aliasWord: 7,
  /** Every word of a multi-word query starts a word of the name or of the aliases. */
  allWords: 8,
  /** The query is inside the display name or the id. */
  substring: 9,
  /** Every word of a multi-word query is in the node's text, and at least one is in its name, id or aliases. */
  allWordsSpread: 10,
  /** A fuzzy match on the display name or id, or the name, id or an alias with two neighbouring letters of the query swapped. */
  fuzzy: 11,
  /** The query is inside the description, the category or a required tool's name. */
  details: 12,
  /** Every word of a multi-word query is inside the description, the category or a tool's name. */
  allWordsDetails: 13,
} as const;

export type MatchStage = (typeof MATCH_STAGE)[keyof typeof MATCH_STAGE];

/** A run of matched characters in the display name, `end` exclusive. */
export interface MatchRange {
  start: number;
  end: number;
}

export interface NodeMatch {
  meta: NodeMetadata;
  stage: MatchStage;
  /** Matched characters of the display name, for highlighting; may be empty. */
  matches: MatchRange[];
}

export interface SearchNodesOptions {
  /** Only nodes with an input that accepts this output type. */
  accepts?: string;
  /** Only nodes with an output that this input type accepts. */
  produces?: string;
  /** At most this many results. */
  limit?: number;
  /** How often each node type was added; breaks ties inside a stage. */
  usage?: Readonly<Record<string, number>>;
}

interface Query {
  text: string;
  compact: string;
  words: string[];
  wordSet: string;
}

const compact = (text: string) => text.replace(/[\s_]+/g, '');

function parseQuery(raw: string): Query {
  const text = normalizeQuery(raw);
  return { text, compact: compact(text), words: text.split(' ').filter(Boolean), wordSet: wordSet(text) };
}

// Words that ask for the same thing in a query of several words: "load
// fastq" and "open fastq" find Input FASTQ.
const SYNONYM_GROUPS: readonly (readonly string[])[] = [['load', 'open', 'import', 'read', 'input']];
const SYNONYMS = new Map(SYNONYM_GROUPS.flatMap(group => group.map(word => [word, group] as const)));
const meaningsOf = (word: string): readonly string[] => SYNONYMS.get(word) ?? [word];

const startsAWord = (entry: IndexedNode, word: string) =>
  entry.wordStarts.some(offset => entry.name.startsWith(word, offset));

const startsAnAliasWord = (entry: IndexedNode, word: string) =>
  entry.aliasWords.some(aliasWord => aliasWord.startsWith(word));

// A shorter query would make most of a category's nodes a match for a
// fragment ("a" for alignment, assembly, annotation).
const MIN_CATEGORY_PREFIX = 3;

/** The stage of a name, alias or category match, or null when only a fuzzy or description match is left. */
function stageOf(entry: IndexedNode, query: Query): MatchStage | null {
  const { text, words } = query;
  const multiWord = words.length > 1 && query.wordSet !== '';
  const inName = (word: string) => meaningsOf(word).some(meaning => startsAWord(entry, meaning));
  if (compact(entry.name) === query.compact || compact(entry.id) === query.compact) return MATCH_STAGE.exact;
  if (multiWord && (entry.nameWordSet === query.wordSet || entry.idWordSet === query.wordSet)) return MATCH_STAGE.exact;
  if (entry.name.startsWith(text)) return MATCH_STAGE.namePrefix;
  if (startsAWord(entry, text)) return MATCH_STAGE.wordPrefix;
  if (multiWord && words.every(inName)) return MATCH_STAGE.allWordsName;
  if (entry.aliases.includes(text)) return MATCH_STAGE.alias;
  if (entry.categoryNames.some(name => name === text || (text.length >= MIN_CATEGORY_PREFIX && name.startsWith(text)))) {
    return MATCH_STAGE.category;
  }
  if (entry.aliases.some(alias => alias.startsWith(text))) return MATCH_STAGE.aliasPrefix;
  if (startsAnAliasWord(entry, text)) return MATCH_STAGE.aliasWord;
  if (multiWord && words.every(word => inName(word) || meaningsOf(word).some(meaning => startsAnAliasWord(entry, meaning)))) {
    return MATCH_STAGE.allWords;
  }
  if (entry.name.includes(text) || entry.id.includes(text)) return MATCH_STAGE.substring;
  return null;
}

/** How well a bare name (a command title, say) matches the query, by the same stages; aliases are its keywords. */
export function nameMatchStage(name: string, query: string, aliases: readonly string[] = []): MatchStage | null {
  const parsed = parseQuery(query);
  if (!parsed.text) return null;
  const entry = indexNode({ id: '', display_name: name, category: '', search_aliases: [...aliases] });
  return stageOf(entry, parsed);
}

function acceptsType(meta: NodeMetadata, type: string): boolean {
  const inputs = { ...meta.input_types?.required, ...meta.input_types?.optional };
  return Object.values(inputs).some(spec => typesCompatible(type, String(spec?.type ?? '')));
}

function producesType(meta: NodeMetadata, type: string): boolean {
  return (meta.return_types ?? []).some(output => typesCompatible(output, type));
}

function mergeRanges(ranges: MatchRange[]): MatchRange[] {
  const sorted = [...ranges].sort((a, b) => a.start - b.start);
  const merged: MatchRange[] = [];
  for (const range of sorted) {
    const last = merged[merged.length - 1];
    if (last && range.start <= last.end) last.end = Math.max(last.end, range.end);
    else merged.push({ ...range });
  }
  return merged;
}

/** The characters of the display name to mark for this match. */
function matchRanges(entry: IndexedNode, query: Query, fuzzyName: ReadonlyArray<readonly [number, number]> | undefined): MatchRange[] {
  const { name } = entry;
  // A lower-cased name of another length would put the marks in the wrong place.
  if (name.length !== entry.meta.display_name.length) return [];
  if (compact(name) === query.compact) return [{ start: 0, end: name.length }];
  const at = (word: string) => {
    const offset = entry.wordStarts.find(start => name.startsWith(word, start)) ?? name.indexOf(word);
    return offset < 0 ? null : { start: offset, end: offset + word.length };
  };
  const whole = at(query.text);
  if (whole) return [whole];
  const words = query.words.length > 1
    ? query.words.map(at).filter((range): range is MatchRange => range !== null)
    : [];
  if (words.length) return mergeRanges(words);
  // Fuse marks single scattered letters too; only runs read as a match.
  return mergeRanges((fuzzyName ?? [])
    .filter(([start, end]) => end - start >= 1)
    .map(([start, end]) => ({ start, end: end + 1 })));
}

interface Candidate {
  entry: IndexedNode;
  stage: MatchStage;
  fuzzyScore: number;
  fuzzyName?: ReadonlyArray<readonly [number, number]>;
  /** Words of the query in the name, id or aliases rather than only in the details; more is better. */
  nameHits?: number;
}

// A name word this short is not a stem: "fast" would lift every Fast* tool for "fastqc".
const MIN_STEM_LENGTH = 5;

/**
 * The query is a longer form of a word of the name ("alignment" of Align,
 * "filtering" of Filter): inside a stage, the tools that do what the query
 * names come first.
 */
function nameHasStemOf(entry: IndexedNode, query: Query): boolean {
  if (query.words.length !== 1) return false;
  return entry.nameWords.some(word => word.length >= MIN_STEM_LENGTH && word.length < query.text.length && query.text.startsWith(word));
}

/**
 * How many words of the query are in the node's name, id or aliases, when
 * every word is somewhere in its text (null when one is not).
 */
function nameHitsOfAllWords(entry: IndexedNode, words: readonly string[]): number | null {
  let hits = 0;
  for (const word of words) {
    if (!entry.text.includes(word)) return null;
    if (entry.name.includes(word) || entry.id.includes(word) || entry.aliases.some(alias => alias.includes(word))) hits += 1;
  }
  return hits;
}

// Shorter words have too many neighbours one swap away.
const MIN_TRANSPOSED_LENGTH = 4;

/**
 * The query with two neighbouring letters swapped, each way it can be: the
 * typo "fatsqc" is one of these away from "fastqc". The fuzzy matcher counts a
 * swap as two edits, too many for a short name.
 */
function transpositions(text: string): string[] {
  if (text.length < MIN_TRANSPOSED_LENGTH || /\s/.test(text)) return [];
  const variants = new Set<string>();
  for (let index = 0; index + 1 < text.length; index += 1) {
    if (text[index] === text[index + 1]) continue;
    variants.add(text.slice(0, index) + text[index + 1] + text[index] + text.slice(index + 2));
  }
  return [...variants];
}

const startsWithAny = (value: string, prefixes: readonly string[]) => prefixes.some(prefix => value.startsWith(prefix));

/**
 * The nodes that match `query`, best first: by stage, then deprecated nodes
 * last, then (words spread over name and description) the most words in the
 * name, then (fuzzy matches only) by fuzzy score, then the names with a word
 * the query is a longer form of, then the most used, the shortest name and
 * the alphabet. An empty query lists every node that passes the type filters,
 * in catalogue order. With `accepts` or `produces`, nodes
 * without a compatible port are left out, not ranked lower.
 */
export function searchNodes(index: NodeIndex, query: string, options: SearchNodesOptions = {}): NodeMatch[] {
  const { accepts, produces, limit = Infinity, usage } = options;
  const passes = (meta: NodeMetadata) => (!accepts || acceptsType(meta, accepts)) && (!produces || producesType(meta, produces));
  const parsed = parseQuery(query);

  if (!parsed.text) {
    const all: NodeMatch[] = [];
    for (const entry of index.nodes) {
      if (all.length >= limit) break;
      if (passes(entry.meta)) all.push({ meta: entry.meta, stage: MATCH_STAGE.exact, matches: [] });
    }
    return all;
  }

  const candidates: Candidate[] = [];
  const unmatched = new Set<IndexedNode>();
  for (const entry of index.nodes) {
    if (!passes(entry.meta)) continue;
    const stage = stageOf(entry, parsed);
    if (stage === null) unmatched.add(entry);
    else candidates.push({ entry, stage, fuzzyScore: 0 });
  }
  if (unmatched.size && parsed.words.length > 1) {
    for (const entry of unmatched) {
      const nameHits = nameHitsOfAllWords(entry, parsed.words);
      if (nameHits) {
        unmatched.delete(entry);
        candidates.push({ entry, stage: MATCH_STAGE.allWordsSpread, fuzzyScore: 0, nameHits });
      }
    }
  }
  if (unmatched.size) {
    const swapped = transpositions(parsed.text);
    if (swapped.length) {
      for (const entry of unmatched) {
        const inName = startsWithAny(compact(entry.name), swapped) || startsWithAny(entry.id, swapped);
        if (!inName && !entry.aliases.some(alias => startsWithAny(alias, swapped))) continue;
        unmatched.delete(entry);
        // A swap in the name or id beats one in an alias only.
        candidates.push({ entry, stage: MATCH_STAGE.fuzzy, fuzzyScore: inName ? 0 : Number.EPSILON });
      }
    }
    for (const result of index.fuzzy()?.search(parsed.text) ?? []) {
      if (!unmatched.delete(result.item)) continue;
      const fuzzyName = result.matches?.find(match => match.key === 'name')?.indices;
      candidates.push({ entry: result.item, stage: MATCH_STAGE.fuzzy, fuzzyScore: result.score ?? 1, fuzzyName });
    }
    for (const entry of unmatched) {
      if (entry.details.includes(parsed.text)) {
        candidates.push({ entry, stage: MATCH_STAGE.details, fuzzyScore: 0 });
      } else if (parsed.words.length > 1 && nameHitsOfAllWords(entry, parsed.words) === 0) {
        candidates.push({ entry, stage: MATCH_STAGE.allWordsDetails, fuzzyScore: 0 });
      }
    }
  }

  const used = (entry: IndexedNode) => usage?.[entry.meta.id] ?? 0;
  const stems = new Map<IndexedNode, boolean>();
  const stem = (entry: IndexedNode) => {
    let value = stems.get(entry);
    if (value === undefined) stems.set(entry, value = nameHasStemOf(entry, parsed));
    return value;
  };
  candidates.sort((a, b) => (
    a.stage - b.stage
    || Number(a.entry.deprecated) - Number(b.entry.deprecated)
    || (b.nameHits ?? 0) - (a.nameHits ?? 0)
    || a.fuzzyScore - b.fuzzyScore
    || Number(stem(b.entry)) - Number(stem(a.entry))
    || used(b.entry) - used(a.entry)
    || a.entry.meta.display_name.length - b.entry.meta.display_name.length
    || a.entry.meta.display_name.localeCompare(b.entry.meta.display_name)
    || a.entry.meta.id.localeCompare(b.entry.meta.id)
  ));
  return candidates.slice(0, limit).map(({ entry, stage, fuzzyName }) => ({
    meta: entry.meta,
    stage,
    matches: stage === MATCH_STAGE.details || stage === MATCH_STAGE.allWordsDetails
      ? []
      : matchRanges(entry, parsed, fuzzyName),
  }));
}
