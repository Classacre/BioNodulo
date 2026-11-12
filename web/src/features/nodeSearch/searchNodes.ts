// Node search: one staged ranking for every place a user looks for a node.
// A name match always beats an alias match, which always beats a fuzzy or a
// description match, whatever the scores inside each stage say.
import type { NodeMetadata } from '../../types';
import { typesCompatible } from '../../utils/typeCompat';
import { indexNode, normalizeQuery, type IndexedNode, type NodeIndex } from './nodeIndex';

/** How a node matched, best first. */
export const MATCH_STAGE = {
  /** The query is the display name or the id (ignoring case, spaces and underscores). */
  exact: 0,
  /** The display name starts with the query. */
  namePrefix: 1,
  /** A word of the display name starts with the query. */
  wordPrefix: 2,
  /** An alias is the query, starts with it, or has a word that does. */
  alias: 3,
  /** Every word of a multi-word query starts a word of the name or the aliases. */
  allWords: 4,
  /** The query is inside the display name or the id. */
  substring: 5,
  /** A fuzzy match on the display name, id or aliases. */
  fuzzy: 6,
  /** The query is inside the description, the category or a required tool's name. */
  details: 7,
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
}

const compact = (text: string) => text.replace(/[\s_]+/g, '');

function parseQuery(raw: string): Query {
  const text = normalizeQuery(raw);
  return { text, compact: compact(text), words: text.split(' ').filter(Boolean) };
}

const startsAWord = (entry: IndexedNode, word: string) =>
  entry.wordStarts.some(offset => entry.name.startsWith(word, offset));

/** The stage of a name or alias match, or null when only a fuzzy or description match is left. */
function stageOf(entry: IndexedNode, query: Query): MatchStage | null {
  const { text } = query;
  if (compact(entry.name) === query.compact || compact(entry.id) === query.compact) return MATCH_STAGE.exact;
  if (entry.name.startsWith(text)) return MATCH_STAGE.namePrefix;
  if (startsAWord(entry, text)) return MATCH_STAGE.wordPrefix;
  if (entry.aliases.some(alias => alias.startsWith(text)) || entry.aliasWords.some(word => word.startsWith(text))) {
    return MATCH_STAGE.alias;
  }
  if (query.words.length > 1 && query.words.every(word => (
    startsAWord(entry, word) || entry.aliasWords.some(aliasWord => aliasWord.startsWith(word))
  ))) return MATCH_STAGE.allWords;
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
}

/**
 * The nodes that match `query`, best first: by stage, then deprecated nodes
 * last, then (fuzzy matches only) by fuzzy score, then the most used, the
 * shortest name and the alphabet. An empty query lists every node that passes
 * the type filters, in catalogue order. With `accepts` or `produces`, nodes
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
  if (unmatched.size) {
    for (const result of index.fuzzy().search(parsed.text)) {
      if (!unmatched.delete(result.item)) continue;
      const fuzzyName = result.matches?.find(match => match.key === 'name')?.indices;
      candidates.push({ entry: result.item, stage: MATCH_STAGE.fuzzy, fuzzyScore: result.score ?? 1, fuzzyName });
    }
    for (const entry of unmatched) {
      if (entry.details.includes(parsed.text)) candidates.push({ entry, stage: MATCH_STAGE.details, fuzzyScore: 0 });
    }
  }

  const used = (entry: IndexedNode) => usage?.[entry.meta.id] ?? 0;
  candidates.sort((a, b) => (
    a.stage - b.stage
    || Number(a.entry.deprecated) - Number(b.entry.deprecated)
    || a.fuzzyScore - b.fuzzyScore
    || used(b.entry) - used(a.entry)
    || a.entry.meta.display_name.length - b.entry.meta.display_name.length
    || a.entry.meta.display_name.localeCompare(b.entry.meta.display_name)
    || a.entry.meta.id.localeCompare(b.entry.meta.id)
  ));
  return candidates.slice(0, limit).map(({ entry, stage, fuzzyName }) => ({
    meta: entry.meta,
    stage,
    matches: stage === MATCH_STAGE.details ? [] : matchRanges(entry, parsed, fuzzyName),
  }));
}
