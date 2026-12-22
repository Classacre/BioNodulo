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
const BEFORE = String.raw`(^|[^A-Za-z0-9_./\\-])`;
const DOUBLE_QUOTED = String.raw`(?:[^"\\\n]|\\[^\n])`;
// An apostrophe inside a single-quoted shell word: '"'"' or '\''.
const QUOTE_BREAK = String.raw`'(?:\\[^\n]|"${DOUBLE_QUOTED}*")+'`;
const SINGLE_QUOTED = String.raw`(?:[^'\n]|${QUOTE_BREAK})`;
const OPTION = String.raw`--?(?:[A-Za-z0-9]+[._-])*(?:${SECRET_TEXT_KEYWORD}|pwd|pass|bearer)`;
// --accessToken, --clientSecret, --apiKey: the only names whose case counts.
const CAMEL_CASE_OPTION = String.raw`--?(?:[A-Za-z0-9]+[._-])*(?:[A-Za-z0-9]+(?:Token|Secret|Passphrase)`
  + String.raw`|[A-Za-z0-9]*(?:[Aa]pi|[Aa]ccess|[Ss]ecret|[Pp]rivate|[Aa]ccount)Key)`;
const ASSIGNED = String.raw`(?:(?:(?:[A-Za-z0-9]+[._-])*${SECRET_TEXT_KEYWORD}|(?:[A-Za-z0-9]+[._-])+(?:pwd|pass)|sshpass)`
  + String.raw`["']?[ \t]*[=:][ \t]*|pwd["']?[ \t]*=[ \t]*(?!["']?(?:[/~\\]|\.\.?[/\\]|[A-Za-z]:[/\\])))`;
// Quoted up to the closing quote; bare up to a blank, ";", "&", a quote or the comma in front of the next pair.
const VALUE = String.raw`"(?=${DOUBLE_QUOTED}*?[A-Za-z0-9])${DOUBLE_QUOTED}+`
  + String.raw`|'(?:(?=[^'\n]*?[A-Za-z0-9])|(?=[^'\n]*${QUOTE_BREAK}))${SINGLE_QUOTED}+`
  + String.raw`|(?=[^\s;&'"]*?[A-Za-z0-9])(?:[^\s;&'",]|,(?![A-Za-z_][A-Za-z0-9_.-]*=))+(?:${QUOTE_BREAK}${SINGLE_QUOTED}*)?`;

const SECRET_SHAPE = new RegExp(SECRET_SHAPE_PATTERN, 'g');
const BASIC_AUTHORIZATION = /(\bAuthorization\s*[:=]\s*["']?Basic\s+)[A-Za-z0-9+/=._~-]+/gi;
const BEARER_AUTHORIZATION = /(\bAuthorization\s*[:=]\s*["']?)bearer\s+[A-Za-z0-9._~+/=-]+/gi;
const NAMED_VALUES = [
  new RegExp(String.raw`${BEFORE}(${OPTION}(?:=|\s+(?!-))|${ASSIGNED})(${VALUE})`, 'gi'),
  new RegExp(String.raw`${BEFORE}(${CAMEL_CASE_OPTION}(?:=|\s+(?!-)))(${VALUE})`, 'g'),
];
// An option quoted together with its value as one word: '--password=two words'.
const QUOTED_OPTIONS = [[OPTION, 'gi'], [CAMEL_CASE_OPTION, 'g']].map(([option, flags]) => new RegExp(
  String.raw`${BEFORE}(?:('${option}=)(${SINGLE_QUOTED}+)|("${option}=)(${DOUBLE_QUOTED}+))`, flags));
// What a parser met after "token:", and a yes or no after any name, are no secrets.
const TOKEN_COLON = /^token["']?[ \t]*:[ \t]+$/i;
const PLAIN_WORD = /^["']?(?:[A-Z]?[a-z]+|[A-Z]+)[.,:!?)\]]*$/;
const NO_VALUE = /^["']?(?:yes|no|true|false|none|null)[.,:!?)\]]*$/i;

const GAP = String.raw`(?:[ \t]|\\\r?\n)`;
const SHELL_WORD = String.raw`(?:[^\s"'\\]|\\[^\n]|"${DOUBLE_QUOTED}*"|'[^'\n]*')+`;
const CURL_SHORT_USER = '-[A-TV-Za-tv-z]*[uU]';
const CURL_LONG_USER = '--(?:proxy-)?user';
// Each group is a password, up to the end of the match. SSHPASS also takes the options without one, so that a long
// run of them is not read again from the next "sshpass" in it.
const CURL_USER = new RegExp(
  String.raw`\s(?:(?:${CURL_SHORT_USER}(?:=|${GAP}*)|${CURL_LONG_USER}(?:=|${GAP}+))`
  + String.raw`(?:"(?:[^:"\\\n]|\\[^\n])*:(${DOUBLE_QUOTED}+)|'(?:[^:'\n]|${QUOTE_BREAK})*:(${SINGLE_QUOTED}+)`
  + String.raw`|[^\s:"']*:(${SHELL_WORD}))`
  + String.raw`|'(?:${CURL_SHORT_USER}|${CURL_LONG_USER}=)(?:[^:'\n]|${QUOTE_BREAK})*:(${SINGLE_QUOTED}+))`, 'g');
const SSHPASS = new RegExp(
  String.raw`\bsshpass(?:(?:\s|\\\r?\n)+-(?:[fdP]${GAP}*\S+|[ehvV]\S*))*`
  + String.raw`(?:(?:\s|\\\r?\n)+(?:-p${GAP}*(?:"(${DOUBLE_QUOTED}+)|'(${SINGLE_QUOTED}+)|(${SHELL_WORD}))|'-p(${SINGLE_QUOTED}+)))?`,
  'g');
// A quoted part of a command (also between \" inside a double-quoted script), or the separator that ends it.
const COMMAND_PART = new RegExp(
  String.raw`\\"(?:(?!\\")[^\n])*\\"|\\(?:\r?\n|[^\n])|'[^'\n]*'|"${DOUBLE_QUOTED}*"|([\n|;&])`, 'g');

const URL_TEXT = /\b([A-Za-z][A-Za-z0-9+.-]{1,15}:\/\/)([^\s/?#@'"<>]*@)?([^\s?#'"<>]*)(\?[^\s#'"<>]*)?/g;
const SIGNATURE_PARTS: ReadonlySet<string> = new Set(URL_SIGNATURE_PARTS);

/** A text value as a reader without the right to its credentials sees it; JSON text is masked member by member. */
export function redactSecretText(text: string): string {
  const parsed = parseContainer(text);
  if (!parsed) return maskText(text);
  try {
    const masked = JSON.stringify(redactInlineSecrets(redactSecrets(parsed)));
    return masked === JSON.stringify(parsed) ? text : masked;
  } catch (error) {
    // JSON texts inside JSON texts, each within the depth limit.
    if (error instanceof RangeError) return maskText(text);
    throw error;
  }
}

/**
 * The same tree with `redactSecretText` applied to every text in it. A list of texts may be the arguments of a
 * command, where an option and its password are two items: it gets the rules of an argument list first.
 */
export function redactInlineSecrets(value: unknown): unknown {
  if (typeof value === 'string') return redactSecretText(value);
  if (Array.isArray(value)) {
    const texts = value.length > 1 && value.every((item): item is string => typeof item === 'string');
    return (texts ? redactArgumentList(value) : value).map(redactInlineSecrets);
  }
  if (value && typeof value === 'object') {
    return Object.fromEntries(Object.entries(value).map(([key, item]) => [key, redactInlineSecrets(item)]));
  }
  return value;
}

function maskText(text: string): string {
  let masked = maskPrintedLists(text)
    .replace(SECRET_SHAPE, REDACTED)
    .replace(BASIC_AUTHORIZATION, `$1${REDACTED}`)
    .replace(BEARER_AUTHORIZATION, `$1${REDACTED}`);
  masked = maskCurlPasswords(masked)
    .replace(SSHPASS, (match, ...groups: string[]) => maskEnd(match, groups.slice(0, 4)));
  for (const quoted of QUOTED_OPTIONS) {
    masked = masked.replace(quoted, (match, before, single, singleValue, double, doubleValue) => {
      const name: string = single ?? double;
      return isSecretValue(singleValue ?? doubleValue, name.slice(1)) ? `${before}${name}${REDACTED}` : match;
    });
  }
  for (const named of NAMED_VALUES) {
    masked = masked.replace(named, (match, before: string, name: string, value: string) => {
      if (NO_VALUE.test(value) || (TOKEN_COLON.test(name) && PLAIN_WORD.test(value))) return match;
      return `${before}${name}${/^["']/.exec(value)?.[0] ?? ''}${REDACTED}`;
    });
  }
  return masked.replace(URL_TEXT, maskUrl);
}

/** The match with the password at its end masked: the one group that took part, if any. */
function maskEnd(match: string, groups: readonly (string | undefined)[]): string {
  const password = groups.find(group => group !== undefined);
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
  for (let flag = commands.length ? matchAt(CURL_USER, text, 0) : null; flag; flag = CURL_USER.exec(text)) {
    for (; next < commands.length && commands[next].start < flag.index; next += 1) reach = Math.max(reach, commands[next].end);
    if (flag.index < reach) {
      masked += text.slice(copied, flag.index) + maskEnd(flag[0], flag.slice(1));
      copied = CURL_USER.lastIndex;
    } else {
      // Not a flag of curl; one of curl's may still start inside it.
      CURL_USER.lastIndex = flag.index + 1;
    }
  }
  return masked + text.slice(copied);
}

// An argument list as Python or JSON prints it, which a script or an error text may quote: ['curl', '-u', 'a:b'].
const PRINTED_STRING = String.raw`'(?:[^'\\\n]|\\[^\n])*'|"(?:[^"\\\n]|\\[^\n])*"`;
const PRINTED_LIST_START = /[[(][ \t]*(?=(?:[A-Za-z]*Path\(|b)?['"])/g;
const PRINTED_ITEM = new RegExp(String.raw`([A-Za-z]*Path\((?=(?:${PRINTED_STRING})\))|b?)(${PRINTED_STRING})\)?`, 'y');
const PRINTED_COMMA = /[ \t]*,[ \t]*/y;
const PRINTED_LIST_END = /[ \t]*,?[ \t]*([\])])/y;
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
