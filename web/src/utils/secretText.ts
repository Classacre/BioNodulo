import { SECRET_SHAPE_PATTERN, SECRET_TEXT_KEYWORD, URL_SIGNATURE_PARTS } from '@bionodulo/contract';
import { isSecretKey, parseContainer, REDACTED, redactSecrets } from './redaction';

// A credential inside an ordinary value: the password of a URL, a token in a
// command, a member of a request body. One rule with the backend
// (redact_value_text in bionodulo/core/credentials.py, where each pattern is
// explained), checked against the contract's INLINE_SECRET_EXAMPLES. The
// website keeps the same code (apps/web/lib/mcp/secret-text.ts); a change
// here goes there too. Where the backend follows a command through its
// launchers and quoted scripts, this reading is simpler and masks more.

// Pieces of the patterns below. No lookbehind: older WebKit cannot read it,
// so what may not stand in front of a name is a group of its own (BEFORE).
const BEFORE = String.raw`(?<before>^|[^A-Za-z0-9_./\\-])`;
const DOUBLE_QUOTED = String.raw`(?:[^"\\\n]|\\[^\n])`;
// An apostrophe inside a single-quoted shell word: '"'"' or '\''.
const QUOTE_BREAK = String.raw`'(?:\\[^\n]|"${DOUBLE_QUOTED}*")+'`;
const SINGLE_QUOTED = String.raw`(?:[^'\n]|${QUOTE_BREAK})`;
// Quotes behind backslashes, as inside a double-quoted script. The value ends at the same run of them with the same
// quote: a longer run is a quote inside it, a shorter one ends the text around it, the other kind is part of it. What
// ends in neither its closing quote nor the end of the line is no value (grep 'password=\"' conf). Five quotings inside
// each other are 31 backslashes; the limit keeps a text of ever longer runs from being read again from each of them.
const ESCAPED_QUOTE = String.raw`(?<esc>\\{1,31})(?<quote>["'])`;
const IN_QUOTES = String.raw`(?:[^\\"'\n]|\\+(?!["'\\])|\k<esc>\\+\k<quote>|\\*(?!\k<quote>)["'])`;
const QUOTES_END = String.raw`(?=\k<esc>\k<quote>|\n|$)`;
// A variable, a command substitution or a placeholder where a credential would be: none itself.
const REFERENCE = String.raw`(?:\$[A-Za-z0-9_]+|\$\{[^{}\n]*\}|\$\([^()\n]*\)|\{\{?[^{}\n]*\}?\}|<[^<>\n]*>`
  + String.raw`|%[A-Za-z0-9_]+%|%[-0-9.]*[A-Za-z])`;
const LETTER_OR_DIGIT = /[\p{L}\p{N}]/u;
const IS_REFERENCE = new RegExp(`^${REFERENCE}$`);
const OPTION = String.raw`--?(?:[A-Za-z0-9]+[._-])*(?:${SECRET_TEXT_KEYWORD}|pwd|pass|bearer)`;
// --accessToken, --clientSecret, --apiKey: the only names whose case counts.
const CAMEL_CASE_OPTION = String.raw`--?(?:[A-Za-z0-9]+[._-])*(?:[A-Za-z0-9]+(?:Token|Secret|Passphrase)`
  + String.raw`|[A-Za-z0-9]*(?:[Aa]pi|[Aa]ccess|[Ss]ecret|[Pp]rivate|[Aa]ccount)Key)`;
const SECRET_NAME = String.raw`(?:(?:[A-Za-z0-9]+[._-])*${SECRET_TEXT_KEYWORD}|(?:[A-Za-z0-9]+[._-])+(?:pwd|pass)|sshpass)`;
// A name in escaped quotes belongs to a value in escaped quotes, or to a bare one (BARE_MEMBER).
const NAME_QUOTE = String.raw`(?:["']?|\\+["'](?=[ \t]*[=:][ \t]*\\+["']))`;
const ASSIGNED = String.raw`(?:${SECRET_NAME}${NAME_QUOTE}[ \t]*[=:][ \t]*`
  + String.raw`|pwd${NAME_QUOTE}[ \t]*=[ \t]*(?!(?:\\*["'])?(?:[/~]|\\(?!\\*["'])|\.\.?[/\\]|[A-Za-z]:[/\\])))`;
// Quoted up to the closing quote; bare up to a blank, ";", "&", a quote or the comma in front of the next pair.
const VALUE = String.raw`"(?=${DOUBLE_QUOTED}*?[A-Za-z0-9])${DOUBLE_QUOTED}+`
  + String.raw`|'(?:(?=[^'\n]*?[A-Za-z0-9])|(?=[^'\n]*${QUOTE_BREAK}))${SINGLE_QUOTED}+`
  + String.raw`|(?=[^\s;&'"]*?[A-Za-z0-9])(?:[^\s;&'",]|,(?![A-Za-z_][A-Za-z0-9_.-]*=))+(?:${QUOTE_BREAK}${SINGLE_QUOTED}*)?`;

const SECRET_SHAPE = new RegExp(SECRET_SHAPE_PATTERN, 'g');
const BASIC_AUTHORIZATION = /(\bAuthorization\s*[:=]\s*["']?Basic\s+)[A-Za-z0-9+/=._~-]+/gi;
const BEARER_AUTHORIZATION = /(\bAuthorization\s*[:=]\s*["']?)bearer\s+[A-Za-z0-9._~+/=-]+/gi;
const NAMED_VALUE = String.raw`(?:${ESCAPED_QUOTE}(?<escaped>${IN_QUOTES}+)${QUOTES_END}|(?<value>${VALUE}))`;
const NAMED_VALUES = [
  new RegExp(String.raw`${BEFORE}(?<name>${OPTION}(?:=|\s+(?!-))|${ASSIGNED})${NAMED_VALUE}`, 'gi'),
  new RegExp(String.raw`${BEFORE}(?<name>${CAMEL_CASE_OPTION}(?:=|\s+(?!-)))${NAMED_VALUE}`, 'g'),
];
// {\"pin_password\": 1234}: such a value ends where its member does.
const BARE_MEMBER = new RegExp(String.raw`${BEFORE}(?<name>${SECRET_NAME}\\+["'][ \t]*[=:][ \t]*)`
  + String.raw`(?<value>${REFERENCE}(?=[\s;&"',}\]\\]|$)|[^\s;&"',}\]\\]+)`, 'gi');
// An option quoted together with its value as one word: '--password=two words'.
const QUOTED_OPTIONS = [[OPTION, 'gi'], [CAMEL_CASE_OPTION, 'g']].map(([option, flags]) => new RegExp(
  String.raw`${BEFORE}(?:(?<single>'${option}=)(?<singleValue>${SINGLE_QUOTED}+)`
  + String.raw`|(?<double>"${option}=)(?<doubleValue>${DOUBLE_QUOTED}+))`, flags));
// What a parser met after "token:", and a yes or no after any name, are no secrets.
const TOKEN_COLON = /^token(?:\\*["'])?[ \t]*:[ \t]+$/i;
const PLAIN_WORD = /^["']?(?:[A-Z]?[a-z]+|[A-Z]+)[.,:!?)\]]*$/;
const NO_VALUE = /^["']?(?:yes|no|true|false|none|null)[.,:!?)\]]*$/i;

// An authorization header in quotes, or as a quoted member, up to the closing quote; without quotes, where it may as well
// be a sentence, the word or the list of parameters behind the scheme. The scheme's name stays.
const BEFORE_HEADER = '(?<before>^|[^A-Za-z0-9_-])';
const AUTHORIZATION = '(?:[A-Za-z0-9]+[_-])*Authorization';
const SCHEME = '(?:(?:AWS4|SCRAM)-[A-Za-z0-9-]+|OAuth2|[A-Za-z]+(?:-[A-Za-z]+)*)';
const SCHEME_AND_BLANK = new RegExp(String.raw`^(${SCHEME})[ \t]+`, 'i');
const SCHEME_ALONE = /^(?:Basic|Bearer|Digest|Token|ApiKey)$/i;
const QUOTED_AUTHORIZATIONS = [
  String.raw`(?<before>^|[^\\])(?<head>(?<esc>\\*)(?<quote>["'])${AUTHORIZATION}[ \t]*[:=][ \t]*)`,
  String.raw`${BEFORE_HEADER}(?<head>${AUTHORIZATION}(?:\\*["'])?\]?[ \t]*[:=][ \t]*(?<esc>\\*)(?<quote>["']))(?![ \t])`,
].map(head => new RegExp(String.raw`${head}(?<value>${IN_QUOTES}+)`, 'gi'));
const HEADER_PARAMETER = String.raw`[A-Za-z0-9_-]+=(?:"(?:[^"\\\n]|\\[^\n])*"|\\+"[^"\n]*"|[^\s"',\\&]+)`;
const HEADER_WORD = '[^\\s"\'`\\\\&;]+';
const HEADER_VALUE = String.raw`(?:${REFERENCE}(?=[\s"'\\&;,.)\]}]|$)`
  + String.raw`|${HEADER_PARAMETER}(?:[ \t]*,[ \t]*${HEADER_PARAMETER})*(?:${HEADER_WORD})?|${HEADER_WORD})`;
const BARE_AUTHORIZATION = new RegExp(
  String.raw`${BEFORE_HEADER}(?<head>${AUTHORIZATION}(?:\\*["'])?\]?[ \t]*[:=][ \t]*)`
  + String.raw`(?<first>${HEADER_VALUE})(?:(?<gap>[ \t]+)(?:(?<second>${HEADER_VALUE})|(?=\\*["'])))?`, 'gi');
// What stands there and is no credential: a reference, a word of a sentence, a status code, code, an address.
const PLAIN_HEADER_WORDS = [
  new RegExp(String.raw`^${REFERENCE}[\\.,:;!?)\]}]*$`),
  /^(?:[A-Z]?[a-z]+|[A-Z]+|[0-9]{1,3})[.,:;!?)\]}]*$/,
  /^[a-z_]+(?:\.[a-z_]+)+\[?$|\(|:\/\//,
];
// The names of the cookies and the attributes of Set-Cookie stay, and so does a sentence after "Cookie:".
const COOKIE_NAME = String.raw`[^\s=;,:"'\\]+`;
const COOKIE_VALUE = String.raw`="?(?:${REFERENCE}(?=[\s;"'\\]|$)|[^\s;"'\\]*)`;
const COOKIE = new RegExp(
  String.raw`${BEFORE_HEADER}(?<head>(?<set>Set-)?Cookie(?:\\*["'])?[ \t]*:[ \t]*(?:\\*["'])?)`
  + String.raw`(?<pairs>${COOKIE_NAME}${COOKIE_VALUE}(?:;[ \t]*${COOKIE_NAME}(?:${COOKIE_VALUE}|(?![^\s=;,"'\\])))*)`, 'gi');
const COOKIE_PAIR = `(${COOKIE_NAME})(${COOKIE_VALUE})`;

const GAP = String.raw`(?:[ \t]|\\\r?\n)`;
const SHELL_WORD = String.raw`(?:[^\s"'\\]|\\[^\n]|"${DOUBLE_QUOTED}*"|'[^'\n]*')+`;
const CURL_SHORT_USER = '-[A-TV-Za-tv-z]*[uU]';
const CURL_LONG_USER = '--(?:proxy-)?user';
// The flag alone, which is looked for first: whose it is, is known before what follows is read. A quoted user name is
// read up to a length: one without a colon would be read to the end of its line again from every flag inside it.
const CURL_FLAG = new RegExp(
  String.raw`\s(?:${CURL_SHORT_USER}|${CURL_LONG_USER}(?=[=\s\\])|'(?:${CURL_SHORT_USER}|${CURL_LONG_USER}=))`, 'g');
const USER_NAME = '{0,1000}:';
// The last group that takes part is the password, up to the end of the match. SSHPASS also takes the options without
// one, so that a long run of them is not read again from the next "sshpass" in it.
const CURL_USER = new RegExp(
  String.raw`\s(?:(?:${CURL_SHORT_USER}(?:=|${GAP}*)|${CURL_LONG_USER}(?:=|${GAP}+))`
  + String.raw`(?:"(?:[^:"\\\n]|\\[^\n])${USER_NAME}(${DOUBLE_QUOTED}+)|'(?:[^:'\n]|${QUOTE_BREAK})${USER_NAME}(${SINGLE_QUOTED}+)`
  + String.raw`|${ESCAPED_QUOTE}(?:(?!:)${IN_QUOTES})${USER_NAME}(?<escaped>${IN_QUOTES}+)${QUOTES_END}|[^\s:"']*:(${SHELL_WORD}))`
  + String.raw`|'(?:${CURL_SHORT_USER}|${CURL_LONG_USER}=)(?:[^:'\n]|${QUOTE_BREAK})${USER_NAME}(${SINGLE_QUOTED}+))`, 'y');
// Where quotes without a backslash follow in the word, they pair up as the shell pairs them. A word that goes on behind
// the escaped quotes (tail) is masked with them. What the quotes hold is read once (the look-ahead), never a part of it.
const SSHPASS = new RegExp(
  String.raw`\bsshpass(?:(?:\s|\\\r?\n)+-(?:[fdP]${GAP}*\S+|[ehvV]\S*))*`
  + String.raw`(?:(?:\s|\\\r?\n)+(?:-p${GAP}*(?:"(${DOUBLE_QUOTED}+)|'(${SINGLE_QUOTED}+)`
  + String.raw`|(?!(?:[^\s"'\\]|\\[^\n])*(?:"${DOUBLE_QUOTED}*"|'[^'\n]*'))(?<opening>${ESCAPED_QUOTE})`
  + String.raw`(?<escaped>(?=(?<held>${IN_QUOTES}+))\k<held>(?:(?<tail>\k<opening>(?:[^\s"'\\]|\\[^\n])+)|${QUOTES_END}))`
  + String.raw`|(${SHELL_WORD}))|'-p(${SINGLE_QUOTED}+)))?`,
  'g');
// A quoted part of a command (also between \" inside a double-quoted script), or the separator that ends it.
const COMMAND_PART = new RegExp(
  String.raw`\\"(?:(?!\\")[^\n])*\\"|\\(?:\r?\n|[^\n])|'[^'\n]*'|"${DOUBLE_QUOTED}*"|([\n|;&])`, 'g');

// The user info ends at the last "@" in front of the path (a password may hold one), but not at that of an image digest;
// a comma or semicolon in front of the next address of a list ends the host, and in front of one with user info also the
// query.
const URL_SCHEME = '[A-Za-z][A-Za-z0-9+.-]{1,15}://';
const URL_TEXT = new RegExp(String.raw`\b(${URL_SCHEME})((?:[^\s/?#@'"<>]*@(?!sha256:))+)?`
  + String.raw`((?:[^\s?#'"<>,;]|[,;](?!${URL_SCHEME}))*)`
  + String.raw`(\?(?:[^\s#'"<>,;]|[,;](?!${URL_SCHEME}[^\s/?#@'"<>]*@))*)?`, 'g');
const SIGNATURE_PARTS: ReadonlySet<string> = new Set(URL_SIGNATURE_PARTS);

// The brackets of a JSON text and of the JSON texts inside it count together (parseContainer allows a text as many).
const JSON_MAX_DEPTH = 100;

/**
 * A text value as a reader without the right to its credentials sees it; JSON text is masked member by member. `levels`
 * is given for a text inside a JSON text only: how many brackets deep it may still be. JSON that needs more reads `***`.
 */
export function redactSecretText(text: string, levels?: number): string {
  const parsed = parseContainer(text);
  if (levels !== undefined && (parsed ? isNestedDeeper(parsed, levels) : isJson(text))) return REDACTED;
  if (!parsed) return maskText(text);
  const masked = JSON.stringify(redactInlineSecrets(redactSecrets(parsed), levels ?? JSON_MAX_DEPTH));
  return masked === JSON.stringify(parsed) ? text : masked;
}

/**
 * The same tree with `redactSecretText` applied to every text in it. A list of texts may be the arguments of a
 * command, where an option and its password are two items: it gets the rules of an argument list first.
 */
export function redactInlineSecrets(value: unknown, levels?: number): unknown {
  if (typeof value === 'string') return redactSecretText(value, levels);
  const left = levels === undefined ? undefined : levels - 1;
  if (Array.isArray(value)) {
    const texts = value.length > 1 && value.every((item): item is string => typeof item === 'string');
    return (texts ? redactArgumentList(value) : value).map(item => redactInlineSecrets(item, left));
  }
  if (value && typeof value === 'object') {
    return Object.fromEntries(Object.entries(value).map(([key, item]) => [key, redactInlineSecrets(item, left)]));
  }
  return value;
}

function isNestedDeeper(value: object, levels: number): boolean {
  let level: unknown[] = [value];
  for (let depth = 0; depth < levels && level.length; depth += 1) {
    level = level.flatMap(container => Object.values(container as object).filter(item => item && typeof item === 'object'));
  }
  return level.length > 0;
}

/** Whether a text that parseContainer does not read is JSON nested too deep for it. */
function isJson(text: string): boolean {
  if (!/^\s*[[{]/.test(text)) return false;
  try {
    JSON.parse(text);
    return true;
  } catch (error) {
    return error instanceof RangeError;
  }
}

type Groups = Readonly<Record<string, string | undefined>>;

/**
 * `text` with each match of `pattern` replaced, but for the character in front that the pattern takes (`before`). That
 * may be the last one of the match before it, as a look-behind would have it.
 */
function maskMatches(text: string, pattern: RegExp, mask: (groups: Groups) => string | undefined): string {
  let masked = '';
  let copied = 0;
  for (let match = matchAt(pattern, text, 0); match; match = pattern.exec(text)) {
    const groups = match.groups as Groups;
    const end = pattern.lastIndex;
    const replaced = mask(groups);
    if (replaced !== undefined) {
      masked += text.slice(copied, match.index + (groups.before ?? '').length) + replaced;
      copied = end;
    }
    pattern.lastIndex = end - 1;
  }
  return masked + text.slice(copied);
}

function maskText(text: string): string {
  let masked = maskPrintedLists(text)
    .replace(SECRET_SHAPE, REDACTED)
    .replace(BASIC_AUTHORIZATION, `$1${REDACTED}`)
    .replace(BEARER_AUTHORIZATION, `$1${REDACTED}`);
  masked = maskCurlPasswords(masked).replace(SSHPASS, (match, ...rest) => {
    const { opening = '', escaped = '', tail } = rest[rest.length - 1] as Groups;
    return tail ? maskEnd(match, [opening + escaped]) : maskEnd(match, rest.slice(0, -3) as (string | undefined)[]);
  });
  for (const quoted of QUOTED_OPTIONS) {
    masked = maskMatches(masked, quoted, ({ single, singleValue, double, doubleValue }) => {
      const name = single ?? double ?? '';
      return isSecretValue(singleValue ?? doubleValue ?? '', name.slice(1)) ? name + REDACTED : undefined;
    });
  }
  masked = maskMatches(maskNamedValues(masked), BARE_MEMBER, ({ name = '', value = '' }) => (
    isNoSecret(name, value) || !isCredential(value) ? undefined : name + REDACTED)).replace(URL_TEXT, maskUrl);
  // Last, because these mask a whole word or header, and with it what the rules above go by.
  if (/authorization/i.test(masked)) {
    for (const quoted of QUOTED_AUTHORIZATIONS) masked = maskMatches(masked, quoted, maskQuotedAuthorization);
    masked = maskMatches(masked, BARE_AUTHORIZATION, maskBareAuthorization);
  }
  if (/cookie/i.test(masked)) {
    masked = maskMatches(masked, COOKIE, ({ head = '', set, pairs = '' }) => (
      head + pairs.replace(new RegExp(COOKIE_PAIR, set ? '' : 'g'), maskCookie)));
  }
  return maskProgramPasswords(masked);
}

/** Masks what stands after a secret's name. */
function maskNamedValues(text: string): string {
  return NAMED_VALUES.reduce((masked, named) => maskMatches(masked, named, ({ name = '', value = '', escaped, esc, quote }) => {
    if (isNoSecret(name, escaped ?? value)) return undefined;
    // A command substitution may hold a credential itself: $(get --token x).
    if (escaped !== undefined && !isCredential(escaped) && maskNamedValues(escaped) === escaped) return undefined;
    const opening = escaped === undefined ? /^["']/.exec(value)?.[0] ?? '' : `${esc}${quote}`;
    return `${name}${opening}${REDACTED}`;
  }), text);
}

function isNoSecret(name: string, value: string): boolean {
  return NO_VALUE.test(value) || (TOKEN_COLON.test(name) && PLAIN_WORD.test(value));
}

/** Whether what stands in a credential's place can be one: it holds a letter or a digit and is no reference to one. */
function isCredential(value: string): boolean {
  return LETTER_OR_DIGIT.test(value) && !IS_REFERENCE.test(value);
}

function isHeaderCredential(word: string): boolean {
  return LETTER_OR_DIGIT.test(word) && !PLAIN_HEADER_WORDS.some(plain => plain.test(word));
}

/** The mask of a bare word, with the punctuation behind it. */
function maskWord(word: string): string {
  return REDACTED + word.slice(lengthWithout(word, '.,:;!?)]}'));
}

/** The length of a text without the run of `marks` at its end; a search for /[marks]+$/ starts anew at each mark in it. */
function lengthWithout(text: string, marks: string): number {
  let end = text.length;
  while (end > 0 && marks.includes(text[end - 1])) end -= 1;
  return end;
}

function maskQuotedAuthorization({ head = '', value = '' }: Groups): string | undefined {
  const [start = '', scheme = ''] = SCHEME_AND_BLANK.exec(value) ?? [];
  if (!isCredential(value.slice(start.length).trim()) || SCHEME_ALONE.test(value)) return undefined;
  // A bearer token is masked together with its scheme, as BEARER_AUTHORIZATION does.
  return head + (scheme.toLowerCase() === 'bearer' ? '' : start) + REDACTED;
}

function maskBareAuthorization({ head = '', first = '', gap = '', second }: Groups): string | undefined {
  const hidesSecond = second !== undefined && isHeaderCredential(second);
  if (second !== undefined && SCHEME_AND_BLANK.exec(`${first} `)?.[1] === first && !PLAIN_HEADER_WORDS[1].test(second)) {
    if (!hidesSecond) return undefined;
    return head + (first.toLowerCase() === 'bearer' ? '' : first + gap) + maskWord(second);
  }
  // Letters in front of a plain word are a sentence, and in front of a quote a scheme (f"Authorization: Token {x}").
  if ((gap && /^[A-Za-z]+$/.test(first)) || !isHeaderCredential(first)) return undefined;
  return head + maskWord(first) + gap + (hidesSecond ? maskWord(second) : second ?? '');
}

function maskCookie(pair: string, name: string, value: string): string {
  const quote = value.startsWith('="') ? '="' : '=';
  return isCredential(value.slice(quote.length)) ? name + quote + REDACTED : pair;
}

/** The match with the password at its end masked: the last group that took part, if any. */
function maskEnd(match: string, groups: readonly (string | undefined)[]): string {
  const password = groups.filter(group => group !== undefined).pop();
  return password === undefined ? match : `${match.slice(0, match.length - password.length)}${REDACTED}`;
}

function signsAUrl(name: string): boolean {
  return isSecretKey(name) || name.toLowerCase().split(/[-_.]/).some(part => SIGNATURE_PARTS.has(part));
}

// The query goes as a whole when one parameter signs or authorises the URL; a plain query stays readable.
function maskUrl(_match: string, scheme: string, userInfo = '', location = '', query = ''): string {
  const signed = query.slice(1).split(/[&;]/).some(parameter => parameter && signsAUrl(parameter.split('=', 1)[0] ?? ''));
  return `${scheme}${userInfo && `${REDACTED}@`}${location}${signed ? `?${REDACTED}` : query}`;
}

function matchAt(pattern: RegExp, text: string, position: number): RegExpExecArray | null {
  pattern.lastIndex = position;
  return pattern.exec(text);
}

/** Where the command that `start` stands in ends, its quoted parts read as a shell reads them. */
function commandEnd(text: string, start: number): number {
  let part = matchAt(COMMAND_PART, text, start);
  while (part && part[1] === undefined) part = COMMAND_PART.exec(text);
  return part ? part.index : text.length;
}

/** Masks the password of each user flag that follows "curl" in the same command. */
function maskCurlPasswords(text: string): string {
  // A curl inside a command already read may stand in a script it quotes, whose quotes pair up in another way: it is
  // read on its own once. Neither reading goes over the same text twice.
  const commands: { start: number; end: number }[] = [];
  let read = 0;
  let readInside = 0;
  for (const { index: start } of text.matchAll(/\bcurl\b/g)) {
    if (start < read && start < readInside) continue;
    const end = commandEnd(text, start);
    if (start < read) readInside = end;
    else read = end;
    commands.push({ start, end });
  }
  let masked = '';
  let copied = 0;
  let next = 0;
  let reach = 0;
  for (let flag = commands.length ? matchAt(CURL_FLAG, text, 0) : null; flag; flag = CURL_FLAG.exec(text)) {
    for (; next < commands.length && commands[next].start < flag.index; next += 1) reach = Math.max(reach, commands[next].end);
    const user = flag.index < reach ? matchAt(CURL_USER, text, flag.index) : null;
    if (!user || (user.groups?.escaped !== undefined && !isCredential(user.groups.escaped))) continue;
    masked += text.slice(copied, flag.index) + maskEnd(user[0], user.slice(1));
    copied = CURL_USER.lastIndex;
    CURL_FLAG.lastIndex = copied;
  }
  return masked + text.slice(copied);
}

// An argument list as Python or JSON prints it, which a script or an error text may quote: ['curl', '-u', 'a:b'].
const PRINTED_STRING = String.raw`'(?:[^'\\\n]|\\[^\n])*'|"(?:[^"\\\n]|\\[^\n])*"`;
const PRINTED_LIST_START = /[[(][ \t]*(?=(?:[A-Za-z]*Path\(|b)?['"])/g;
const PRINTED_ITEM = new RegExp(String.raw`([A-Za-z]*Path\((?=(?:${PRINTED_STRING})\))|b?)(${PRINTED_STRING})\)?`, 'y');
const PRINTED_COMMA = /[ \t]*,[ \t]*/y;
const PRINTED_LIST_END = /[ \t]*(?:,[ \t]*)?([\])])/y;
const PRINTED_ESCAPES: ReadonlyMap<string, string> = new Map(
  [['n', '\n'], ['r', '\r'], ['t', '\t'], ['b', '\b'], ['f', '\f'], ['v', '\v'], ['a', '\x07']]);

function maskPrintedLists(text: string): string {
  let masked = '';
  let copied = 0;
  // The patterns keep no position between two rounds: an argument is read by this function too.
  let position = 0;
  for (let opening = matchAt(PRINTED_LIST_START, text, 0); opening; opening = matchAt(PRINTED_LIST_START, text, position)) {
    const literals: { start: number; text: string }[] = [];
    let end = opening.index + opening[0].length;
    for (let next: number | undefined = end; next !== undefined;) {
      const item = matchAt(PRINTED_ITEM, text, next);
      if (!item) break;
      const path = item[1].endsWith('(');
      literals.push({ start: next + item[1].length, text: item[2] });
      // The bracket after a string that is no Path(...) closes the list.
      end = next + item[1].length + item[2].length + (path ? 1 : 0);
      const comma = matchAt(PRINTED_COMMA, text, end);
      next = comma ? end + comma[0].length : undefined;
    }
    const closing = literals.length ? matchAt(PRINTED_LIST_END, text, end) : null;
    position = end;
    if (closing?.[1] !== (text[opening.index] === '[' ? ']' : ')')) continue;
    const values = literals.map(literal => printedValue(literal.text));
    redactArgumentList(values).map(maskText).forEach((shown, index) => {
      if (shown === values[index]) return;
      const { start, text: literal } = literals[index];
      masked += text.slice(copied, start) + printed(shown, literal[0]);
      copied = start + literal.length;
    });
  }
  return masked + text.slice(copied);
}

function printedValue(literal: string): string {
  return literal.slice(1, -1).replace(/\\(?:x([0-9A-Fa-f]{2})|u([0-9A-Fa-f]{4})|U([0-9A-Fa-f]{8})|([^\n]))/g,
    (escape, x?: string, u?: string, long?: string, character?: string) => {
      if (character !== undefined) return PRINTED_ESCAPES.get(character) ?? (`\\'"/`.includes(character) ? character : escape);
      const code = parseInt(x ?? u ?? long ?? '', 16);
      return code <= 0x10ffff ? String.fromCodePoint(code) : escape;
    });
}

function printed(value: string, quote: string): string {
  const json = JSON.stringify(value);
  return quote === '"' ? json : `'${json.slice(1, -1).replace(/\\"/g, '"').replace(/'/g, String.raw`\'`)}'`;
}

// What the next argument is.
type Expected = '' | 'user' | 'password' | 'secret' | 'pass phrase' | 'script' | 'shell option' | 'value';
interface PasswordFlag {
  programs: RegExp;
  flag: RegExp;
  /** What the flag hands over: a password, a user with the password (user:x, user,x, user%x) or openssl's pass:x. */
  value: 'password' | 'user' | 'pass phrase';
  /** The value is only ever the next argument, or only ever part of the same one (mysql asks for it after a bare -p). */
  only?: 'separate' | 'attached';
  /** Read only behind the program's login command. */
  login?: boolean;
}

// Programs that take a password on a flag no keyword names. Each pattern ends where the value begins.
const PASSWORD_FLAGS: readonly PasswordFlag[] = [
  { programs: /^curl$/, flag: new RegExp(`^(?:${CURL_LONG_USER}(?:=|$)|${CURL_SHORT_USER})`), value: 'user' },
  { programs: /^lftp$/, flag: /^-u/, value: 'user' },
  { programs: /^(?:smbclient|smbget|net|rpcclient|smbcacls|smbcquotas|smbtree)$/, flag: /^(?:-U|--user(?:name)?(?:=|$))/, value: 'user' },
  { programs: /^(?:mysql(?:dump|admin|import|check|show|slap|pump|binlog)?|mariadb(?:-[a-z]+)?)$/, flag: /^-p/, value: 'password', only: 'attached' },
  { programs: /^(?:docker|podman|nerdctl|buildah|skopeo|oras|helm|crane|az|apptainer|singularity)$/, flag: /^-p/, value: 'password', login: true },
  { programs: /^(?:synapse|mongo(?:sh|dump|restore|export|import|stat|top|files)?)$/, flag: /^-p/, value: 'password' },
  { programs: /^(?:unzip|zip|sqlcmd|bcp)$/, flag: /^-P/, value: 'password' },
  { programs: /^7z[arz]?$/, flag: /^-[pP]/, value: 'password', only: 'attached' },
  { programs: /^openssl$/, flag: /^-[kK]$/, value: 'password', only: 'separate' },
  { programs: /^openssl$/, flag: /^-pass(?:in|out)$/, value: 'pass phrase', only: 'separate' },
  { programs: /^redis-cli$/, flag: /^-a$/, value: 'password', only: 'separate' },
];
const SCRIPT_PROGRAM = /(?:^|[/\\])(?:((?:ba|da|z|k|a)?sh)|python[0-9.]*)(?:\.exe)?$/i;
const SSHPASS_PROGRAM = /(?:^|[/\\])sshpass(?:\.exe)?$/i;
const SECRET_OPTION = [new RegExp(`^(?:${OPTION})$`, 'i'), new RegExp(`^(?:${CAMEL_CASE_OPTION})$`)];
// NAME=value and "Name: value", also as the value of another option (--env=PGPASSWORD=x), and an authorization header.
const OUTER_OPTION = '(?:--?[A-Za-z][A-Za-z0-9_.-]*=)?';
const SECRET_PAIR = [
  new RegExp(String.raw`^(${OUTER_OPTION}(?:${OPTION}=|${ASSIGNED}))([\s\S]+)$`, 'i'),
  new RegExp(String.raw`^(${OUTER_OPTION}${CAMEL_CASE_OPTION}=)([\s\S]+)$`),
  new RegExp(String.raw`^(${OUTER_OPTION}(?:Proxy-)?Authorization[ \t]*:[ \t]*(?:(?!bearer\b)[A-Za-z][A-Za-z0-9._-]*[ \t]+)?)(\S[\s\S]*)$`, 'i'),
];
const OPTION_SHAPED = /^(?:--[A-Za-z][A-Za-z0-9_.-]*(?:=[\s\S]*)?|-[A-Za-z])$/;
const URL_ARGUMENT = /^((?:(?:[^=\s]*=){1,2}|-[A-Za-z])?[A-Za-z][A-Za-z0-9+.-]{1,15}:\/\/)([\s\S]*)$/;

/**
 * The secrets of a command given as an argument list masked, one argument for each one given: the value after an
 * option that names a secret, after curl's -u and sshpass's -p, and on the password flags above. A program's flags
 * are read behind its name anywhere in the list. The text rule reads each argument afterwards.
 */
function redactArgumentList(args: readonly string[]): string[] {
  // The flags of the programs named so far.
  const flags = new Set<PasswordFlag>();
  let login = false;
  const shown: string[] = [];
  let expected: Expected = '';
  let script: '' | 'shell' | 'python' = '';
  let sshpassOptions = false;
  for (const argument of args) {
    const valueOf: Expected = expected;
    expected = '';
    const opensScript = script !== '' && !valueOf && /^-[A-Za-z]*c$/.test(argument);
    const interpreter = SCRIPT_PROGRAM.exec(argument);
    if (interpreter) script = interpreter[1] ? 'shell' : 'python';
    else if (valueOf !== 'shell option' && (valueOf || !argument.startsWith('-'))) script = '';
    else if (script === 'shell' && !valueOf && /^-[A-Za-z]*[oO]$/.test(argument)) expected = 'shell option';

    const value = valueOf && maskExpected(argument, valueOf);
    if (value) {
      shown.push(value);
      continue;
    }
    if (sshpassOptions && !valueOf) {
      if (argument.startsWith('-')) {
        const option = /^-[^pfdP]*([pfdP]?)([\s\S]*)$/.exec(argument);
        const [letter, attached] = [option?.[1], option?.[2]];
        if (letter && !attached) expected = letter === 'p' ? 'password' : 'value';
        shown.push(letter === 'p' && attached ? `${argument.slice(0, -attached.length)}${REDACTED}` : argument);
        continue;
      }
      sshpassOptions = false;
    }
    if (SSHPASS_PROGRAM.test(argument)) sshpassOptions = true;
    const flag: { shown: string; next: Expected } | null = valueOf ? null : maskPasswordFlag(flags, login, argument);
    const program = /\bcurl\b/.test(argument) ? 'curl' : programName(argument);
    for (const known of PASSWORD_FLAGS) if (known.programs.test(program)) flags.add(known);
    login ||= argument === 'login';
    if (flag) {
      shown.push(flag.shown);
      expected = flag.next;
    } else if (SECRET_OPTION.some(option => option.test(argument))) {
      expected = 'secret';
      shown.push(argument);
    } else if (opensScript) {
      expected = 'script';
      shown.push(argument);
    } else {
      // A script is no single value: "PGPASSWORD=x psql ..." keeps the rest of its text.
      const pair = valueOf === 'script' ? argument : maskSecretPair(argument);
      shown.push(pair !== argument ? pair
        : maskUrlUserInfo(valueOf === 'script' ? argument : maskSecretPairs(argument)));
    }
  }
  const password = htpasswdPassword(args);
  if (password >= 0) shown[password] = REDACTED;
  return shown;
}

/** The value of a flag or an option masked, or '' where an argument is not the value that was expected. */
function maskExpected(argument: string, valueOf: Expected): string {
  if (valueOf === 'user') return maskUserPassword(argument);
  if (valueOf === 'password' && argument) return REDACTED;
  if (valueOf === 'secret' && isSecretValue(argument)) return REDACTED;
  return valueOf === 'pass phrase' && argument.startsWith('pass:') ? `pass:${REDACTED}` : '';
}

/** An argument read as one of `flags`, its password masked, and what the next argument is. */
function maskPasswordFlag(flags: ReadonlySet<PasswordFlag>, login: boolean, argument: string): { shown: string; next: Expected } | null {
  for (const known of flags) {
    const name = known.login && !login ? undefined : known.flag.exec(argument)?.[0];
    if (name === undefined) continue;
    const value = argument.slice(name.length);
    if (value && known.only !== 'separate') return { shown: name + maskExpected(value, known.value), next: '' };
    if (!value && known.only !== 'attached') return { shown: argument, next: known.value };
  }
  return null;
}

// The same flags in a command written as text ("mysql -px reads | gzip > r.gz"). The text is read once, from left to
// right, into commands and their words; "<" and ">" end a word, except around a placeholder (-p<password>).
const PASSWORD_PROGRAM = new RegExp(
  String.raw`\b(?:${PASSWORD_FLAGS.slice(1).map(({ programs }) => programs.source.slice(1, -1)).join('|')}|htpasswd)\b`, 'i');
const LINE_PART = new RegExp(
  String.raw`(?<end>[\n|;&(${'`'}])|(?<quoted>\\"(?:(?!\\")[^\n])*\\"|'[^'\n]*'|"${DOUBLE_QUOTED}*")|<[^\s<>|;&(${'`'}'"\\]*>`
  + String.raw`|(?<blank>(?:[ \t\r\f\v]|\\\r?\n)+|[<>])|\\[^\n]|[^\s<>|;&(${'`'}'"\\]+|[^\n]`, 'g');
// The parts of a word that say less than they show; a NUL stands for the quoting around a script.
const WORD_PART = new RegExp(
  String.raw`\\"(?<escaped>(?:(?!\\")[^\n])*)\\"|'(?<single>[^'\n]*)'|"(?<double>${DOUBLE_QUOTED}*)"|\\(?<character>[^\n])|\0`, 'g');
const DOUBLE_QUOTED_ESCAPE = /\\([$`"\\\n])/g;
const SCRIPT_DEPTH = 3;
// What may stand in front of a command: a prompt, a trace mark, the mark of a list, a word of the shell or a Dockerfile.
const BEFORE_A_COMMAND: ReadonlySet<string> = new Set(
  '$ # % ! { - + ++ +++ then do else elif if while until exec command eval RUN'.split(' '));
const LAUNCHER = new RegExp('^(?:env|sudo|doas|time|nice|nohup|setsid|timeout|stdbuf|xargs|ssh|sshpass|wsl|docker|podman|nerdctl'
  + '|kubectl|oc|apptainer|singularity|conda|mamba|micromamba|pixi)$');

interface Word { start: number; end: number; quotedStart: number; quotedEnd: number }
/** A password in a text: where it begins, where its word ends, and the closing quote that has to stay. */
interface FoundPassword { start: number; end: number; closing: string }

/** Masks the passwords that a program takes on a flag of its own, in every command of a text. */
function maskProgramPasswords(text: string): string {
  if (!PASSWORD_PROGRAM.test(text)) return text;
  const found: FoundPassword[] = [];
  findProgramPasswords(text, text, 0, 0, found);
  let masked = '';
  let copied = 0;
  // A word masked as a whole may quote a script with a password of its own.
  for (const { start, end, closing } of found.sort((one, other) => one.start - other.start || other.end - one.end)) {
    if (start < copied) continue;
    masked += text.slice(copied, start) + REDACTED + closing;
    copied = end;
  }
  return masked + text.slice(copied);
}

/** Adds the passwords in `script` to `found`: the whole `text`, or the view of a script it quotes at `offset`. */
function findProgramPasswords(text: string, script: string, offset: number, depth: number, found: FoundPassword[]): void {
  let words: Word[] = [];
  let commandStart = 0;
  let word: Word = { start: 0, end: 0, quotedStart: -1, quotedEnd: -1 };
  const endWord = (end: number, next: number) => {
    if (end > word.start) words.push({ ...word, end });
    word = { start: next, end: next, quotedStart: -1, quotedEnd: -1 };
  };
  const endCommand = (end: number) => {
    if (words.length && PASSWORD_PROGRAM.test(script.slice(commandStart, end))) readProgramCommand(text, script, words, offset, depth, found);
    words = [];
  };
  for (const part of script.matchAll(LINE_PART)) {
    const { end, quoted, blank } = part.groups as Groups;
    const next = part.index + part[0].length;
    if (quoted !== undefined) {
      if (word.quotedStart < 0) word.quotedStart = part.index;
      word.quotedEnd = next;
    } else if (end !== undefined || blank !== undefined) {
      endWord(part.index, next);
      if (end === undefined) continue;
      endCommand(part.index);
      commandStart = next;
    }
  }
  endWord(script.length, script.length);
  endCommand(script.length);
}

/**
 * Follows one command as redactArgumentList does an argument list, but a program's flags count only behind the first
 * word of the command, or, where that word runs another program (sudo, docker run), behind any later one that may be a
 * program. A path behind "find" is none: find /data/mysql -print.
 */
function readProgramCommand(text: string, script: string, words: Word[], offset: number, depth: number, found: FoundPassword[]): void {
  let flags = new Set<PasswordFlag>();
  let login = false;
  let program = '';
  let findsFiles = false;
  let htpasswd = -1;
  let expected: Expected = '';
  const values = words.map(({ start, end }) => wordValue(script.slice(start, end)));
  words.forEach((word, position) => {
    const value = values[position];
    const launched = LAUNCHER.test(program);
    // A log line names what follows: "Command failed: mysql -px".
    if ((!program && BEFORE_A_COMMAND.has(value)) || (value.endsWith(':') && !launched && !PASSWORD_PROGRAM.test(program))) {
      [flags, login, program, findsFiles, htpasswd, expected] = [new Set<PasswordFlag>(), false, '', false, -1, ''];
      return;
    }
    const valueOf = expected;
    expected = '';
    let shown = valueOf && maskExpected(value, valueOf);
    const flag = valueOf ? null : maskPasswordFlag(flags, login, value);
    if (flag) [shown, expected] = [flag.shown, flag.next];
    login ||= value === 'login';
    const mayBeProgram = /[/\\]bin[/\\][^/\\]+$/.test(value) || (!/[:=]/.test(value) && !(findsFiles && /[/\\]/.test(value)));
    if (program ? launched && mayBeProgram : !/^[A-Za-z_][A-Za-z0-9_]*=/.test(value)) {
      const name = programName(value);
      findsFiles ||= name === 'find';
      program ||= name || value;
      // The password of curl is maskCurlPasswords' to find.
      const named = PASSWORD_FLAGS.slice(1).filter(({ programs }) => programs.test(name));
      // -passin is openssl's, not a password behind the -p of another program named in the command.
      flags = new Set([...flags, ...named].sort((one, other) => Number(other.value === 'pass phrase') - Number(one.value === 'pass phrase')));
      if (name === 'htpasswd' && htpasswd < 0) htpasswd = position;
    }
    if (shown && shown !== value) addPassword(text, script, word, shown.length - REDACTED.length, offset, found);
    else if (depth < SCRIPT_DEPTH && word.quotedStart >= 0 && PASSWORD_PROGRAM.test(script.slice(word.quotedStart, word.quotedEnd))) {
      // What a line of code writes behind the quotes is no part of the script: run("mysql -px").
      const goesOn = word.quotedEnd < word.end && !')]},.;:='.includes(script[word.quotedEnd]);
      const view = scriptView(script.slice(word.quotedStart, goesOn ? word.end : word.quotedEnd));
      findProgramPasswords(text, view, offset + word.quotedStart, depth + 1, found);
    }
  });
  const password = htpasswd < 0 ? -1 : htpasswdPassword(values.slice(htpasswd));
  if (password >= 0) addPassword(text, script, words[htpasswd + password], 0, offset, found);
}

/** What the program gets of a word, its quoting removed. */
function wordValue(word: string): string {
  return /[\\'"\0]/.test(word) ? word.replace(WORD_PART, (...match) => partValue(match[match.length - 1] as Groups)).replace(/\0/g, '') : word;
}

function partValue({ escaped, single, double, character }: Groups): string {
  return double?.replace(DOUBLE_QUOTED_ESCAPE, '$1') ?? escaped ?? single ?? character ?? '';
}

/** Adds what the program gets of a word behind its first `kept` characters, unless it is no credential. */
function addPassword(text: string, script: string, word: Word, kept: number, offset: number, found: FoundPassword[]): void {
  const written = script.slice(word.start, word.end);
  if (!isCredential(wordValue(written).slice(kept))) return;
  const end = offset + word.start + lengthWithout(written, '\0');
  let seen = 0;
  let read = 0;
  for (const part of written.matchAll(WORD_PART)) {
    if (seen + part.index - read > kept) break;
    seen += part.index - read;
    const groups = part.groups as Groups;
    const value = partValue(groups).replace(/\0/g, '');
    if (seen + value.length > kept) {
      let start = part.index;
      let closing = '';
      const quoted = groups.double ?? groups.single ?? groups.escaped;
      if (quoted !== undefined) {
        // The password begins inside a quoted part, whose closing quote stays.
        const quote = groups.escaped === undefined ? 1 : 2;
        start += quote;
        while (seen < kept || written[start] === '\0') {
          if (written[start] !== '\0') seen += 1;
          start += groups.double !== undefined && /^\\[$`"\\\n]/.test(written.slice(start, start + 2)) ? 2 : 1;
        }
        const last = part.index + quote + lengthWithout(quoted, '\0');
        closing = text.slice(offset + word.start + last, offset + word.start + part.index + part[0].length);
      }
      found.push({ start: offset + word.start + start, end, closing });
      return;
    }
    seen += value.length;
    read = part.index + part[0].length;
  }
  found.push({ start: offset + word.start + read + kept - seen, end, closing: '' });
}

/**
 * The script a shell word quotes, as long as the word: its own quoting characters are NUL, and a run of escapes is as
 * many NUL and then the characters it stands for.
 */
function scriptView(word: string): string {
  const unescape = (run: string, escape: RegExp) => {
    const characters = run.replace(escape, '$1');
    return '\0'.repeat(run.length - characters.length) + characters;
  };
  return word.replace(new RegExp(String.raw`'([^'\n]*)'|"(${DOUBLE_QUOTED}*)"|((?:\\(?:\r?\n|[^\n]))+)`, 'g'),
    (_match, single?: string, double?: string, escaped?: string) => {
      if (single !== undefined) return `\0${single}\0`;
      if (double === undefined) return unescape(escaped ?? '', /\\(\r?\n|[^\n])/g);
      return `\0${double.replace(/(?:\\[$`"\\\n])+/g, run => unescape(run, DOUBLE_QUOTED_ESCAPE))}\0`;
    });
}

/** Where htpasswd's -b puts the password: the last of the file (left out with -n), the user and the password. */
function htpasswdPassword(args: readonly string[]): number {
  let position = args.findIndex(argument => programName(argument) === 'htpasswd') + 1;
  if (position === 0) return -1;
  let flags = '';
  for (; args[position]?.length > 1 && args[position].startsWith('-') && args[position] !== '--'; position += 1) {
    const [, letters = '', valued = '', value = ''] = /^-([^Cr]*)([Cr]?)([\s\S]*)$/.exec(args[position]) ?? [];
    flags += letters;
    if (valued && !value) position += 1;
  }
  if (args[position] === '--') position += 1;
  position += flags.includes('n') ? 1 : 2;
  return flags.includes('b') && !flags.includes('D') && position < args.length ? position : -1;
}

/** A program's base name in lower case, without .exe, .cmd or .bat. */
function programName(argument: string): string {
  return argument.slice(Math.max(argument.lastIndexOf('/'), argument.lastIndexOf('\\')) + 1).toLowerCase()
    .replace(/(.)\.(?:exe|cmd|bat)$/, '$1');
}

function maskUserPassword(user: string): string {
  return user.replace(/([:,%])[\s\S]+$/, `$1${REDACTED}`);
}

/** Whether an argument, or the rest of one, is the value of the secret named in front of it. */
function isSecretValue(value: string, name = ''): boolean {
  const first = value.trim().split(/\s+/)[0];
  if (!first || NO_VALUE.test(value.trim())) return false;
  if (TOKEN_COLON.test(name) && PLAIN_WORD.test(first)) return false;
  return Boolean(name) || !OPTION_SHAPED.test(value);
}

function maskSecretPair(pair: string): string {
  const assignment = SECRET_PAIR.map(pattern => pattern.exec(pair)).find(Boolean);
  return assignment && isSecretValue(assignment[2], assignment[1]) ? assignment[1] + REDACTED : pair;
}

/** An argument that is a list of NAME=value pairs (a form body, a connection string), its secret values masked. */
function maskSecretPairs(argument: string): string {
  if (!argument.includes('=')) return argument;
  for (const separator of [/(&)/, /(;)/, /(\s+)/, /(,)/]) {
    const parts = argument.split(separator);
    if (parts.length > 1 && parts.every((part, index) => index % 2 === 1 || !part || part.includes('='))) {
      return parts.map(maskSecretPair).join('');
    }
  }
  return argument;
}

/** The user info of an argument that is one URL, whatever characters its password holds. */
function maskUrlUserInfo(argument: string): string {
  const url = URL_ARGUMENT.exec(argument);
  if (!url) return argument;
  const [, scheme, rest] = url;
  const authority = rest.split(/[/?#]/, 1)[0];
  let at = authority.lastIndexOf('@');
  if (at < 0) {
    // "user:pa/ss@host": what looks like a port is none, so the password holds the slash.
    const [, port] = /^[^:]*:([\s\S]*)$/.exec(authority) ?? [];
    if (!port || /^\d+$/.test(port) || authority.startsWith('[')) return argument;
    at = rest.lastIndexOf('@');
  }
  return at < 0 ? argument : `${scheme}${REDACTED}@${rest.slice(at + 1)}`;
}
