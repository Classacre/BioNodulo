import { SECRET_SHAPE_PATTERN, SECRET_TEXT_KEYWORD, URL_SIGNATURE_PARTS } from '@bionodulo/contract';
import { holdsMembers, isSecretKey, parseContainer, REDACTED, redactSecrets } from './redaction';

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
  // The header of a YAML block is none (maskNamedLines).
  + String.raw`|(?![|>][-+0-9]{1,2}(?:[ \t]+#|[ \t]*\r?\n))`
  + String.raw`(?=[^\s;&'"]*?[A-Za-z0-9])(?:[^\s;&'",]|,(?![A-Za-z_][A-Za-z0-9_.-]*=))+(?:${QUOTE_BREAK}${SINGLE_QUOTED}*)?`;

const SECRET_SHAPE = new RegExp(SECRET_SHAPE_PATTERN, 'g');
const BASIC_AUTHORIZATION = /(\bAuthorization\s*[:=]\s*["']?Basic\s+)[A-Za-z0-9+/=._~-]+/gi;
const BEARER_AUTHORIZATION = /(\bAuthorization\s*[:=]\s*["']?)bearer\s+[A-Za-z0-9._~+/=-]+/gi;
const NAMED_VALUE = String.raw`(?:${ESCAPED_QUOTE}(?<escaped>${IN_QUOTES}+)${QUOTES_END}|(?<value>${VALUE}))`;
const NAMED_VALUES = [
  new RegExp(String.raw`${BEFORE}(?<name>${OPTION}(?:=|\s+(?!-))|${ASSIGNED})${NAMED_VALUE}`, 'gi'),
  new RegExp(String.raw`${BEFORE}(?<name>${CAMEL_CASE_OPTION}(?:=|\s+(?!-)))${NAMED_VALUE}`, 'g'),
];
// {"pin_password": 1234, "a": 1}, {"password": [1, 2], "a": 1}: numbers that are the value of a member, and the
// punctuation around them, which the bare word above takes in. The same stands behind a text that ends in a secret's name
// (["password:", 1], "a"): the quote that closes that text is no opening one. In Python a call may stand there too, up to
// the quote of its first argument: {'password': SecretStr('x')}. A line end may be written as \n. A number right behind a
// closing bracket is no member of anything, and the bare word is masked as one.
const JSON_NUMBER = String.raw`NaN|-?(?:Infinity|(?:0|[1-9][0-9]*)(?:\.[0-9]+)?(?:[eE][+-]?[0-9]+)?)`;
const MEMBER_NAME_END = /["'][ \t]*:[ \t]*$/;
const PRINTED_NUMBER = String.raw`(?:${JSON_NUMBER}|true|false|null|True|False|None)(?![A-Za-z0-9_.+-])`;
const PRINTED_NUMBERS = new RegExp(PRINTED_NUMBER, 'g');
const BETWEEN = String.raw`(?:[ \t\r,:([{]|[)\]}](?![ \t]*[A-Za-z0-9*-])|\\+[nrt]|\*\*\*|${PRINTED_NUMBER})`;
const BETWEEN_TEXTS = new RegExp(`^${BETWEEN}+$`);
const BEHIND_A_TEXT = new RegExp(String.raw`^(?<quote>["']?)(?<between>[ \t\r]*[,\])}]${BETWEEN}*)$`);
const CALL = /^[A-Za-z_][A-Za-z0-9_.]*\($/;
// {\"pin_password\": 1234}: such a value ends where its member does.
const BARE_MEMBER = new RegExp(String.raw`${BEFORE}(?<name>${SECRET_NAME}\\+["'][ \t]*[=:][ \t]*)`
  + String.raw`(?<value>${REFERENCE}(?=[\s;&"',}\]\\]|$)|[^\s;&"',}\]\\]+)`, 'gi');
// An option quoted together with its value as one word: '--password=two words'.
const QUOTED_OPTIONS = [[OPTION, 'gi'], [CAMEL_CASE_OPTION, 'g']].map(([option, flags]) => new RegExp(
  String.raw`${BEFORE}(?:(?<single>'${option}=)(?<singleValue>${SINGLE_QUOTED}+)`
  + String.raw`|(?<double>"${option}=)(?<doubleValue>${DOUBLE_QUOTED}+))`, flags));
// "pass" and "pwd" on their own name a password as a quoted member ({'pass': 'x'}), in a form body (user=a&pass=x, a
// name without "?" or "&" in front only when "&" follows) and beside a user name (maskNamedLines), and never with such a
// value: a yes, a result or a count of a quality report, or the working directory.
const NO_PASSWORD = new RegExp(String.raw`^(?:yes|no|true|false|none|null|ok|passed|fail|failed|[0-9][0-9.,:/%+-]*`
  + String.raw`|(?:[/~]|\.\.?[/\\]|[A-Za-z]:[/\\]|\\\\)[^\n]*)$`, 'i');
const QUOTED_PASS = new RegExp(String.raw`(?<before>^|[^\\])(?<name>\\*["'](?:pass|pwd)\\*["']\]?[ \t]*(?:=>|[:=])[ \t]*)`
  + String.raw`(?<esc>\\{0,31})(?<quote>["'])(?<value>${IN_QUOTES}+)${QUOTES_END}`, 'gi');
const FORM_PASS = new RegExp(
  String.raw`(?:(?<mark>[?&])|${BEFORE})(?<name>(?:pass|pwd)=)(?<value>[^\s&"'#;<>\\]+)(?=(?<more>&)?)`, 'gi');
// A line that ends behind a secret's name, with the header of a YAML block or with nothing; the lines "name: value"; and
// one word or one string in quotes, with a comma or semicolon and a comment behind it.
const LINE_START = String.raw`^(?<column>[ \t]*(?:-[ \t]+)*)`;
const NAMED_LINE = new RegExp(String.raw`${LINE_START}(?<quote>["']?)(?<name>${SECRET_NAME}|pass|pwd)\k<quote>[ \t]*:`
  + String.raw`(?<block>[ \t]*[|>][-+0-9]{0,2})?(?:[ \t]+#[^\n]*)?[ \t]*\r?$`, 'i');
const PAIR_LINE = new RegExp(String.raw`${LINE_START}(?:(?:export|set)[ \t]+)?(?<quote>["']?)(?<name>[A-Za-z_][A-Za-z0-9_.-]*)\k<quote>`
  + String.raw`[ \t]*[:=][ \t]*(?<value>[^\n]*)$`, 'i');
const LONE_VALUE = new RegExp(String.raw`(?:"(?<double>${DOUBLE_QUOTED}+)"|'(?<single>(?:[^'\n]|'')+)'|(?<word>[^ \t\r\f\v]+?))`
  + String.raw`[,;]?(?:[ \t]+#[^\n]*)?[ \t]*\r?$`, 'y');
// A line of one word that is the next setting and not the value of the name above it: a variable in capitals with a value.
// "=" at the end pads a key in base64.
const VARIABLE_LINE = /[A-Z_][A-Z0-9_]*=[^=\s]/y;
const USER_NAME_LINE = /^(?:user(?:_?name)?|login)$/i;
const PASS_NAME = /^(?:pass|pwd)$/i;
// What a parser met after "token:", and a yes or no after any name, are no secrets. The brackets of JSON may stand behind
// the latter: [{"password":null},{"a":1}].
const TOKEN_COLON = /^token(?:\\*["'])?[ \t]*:[ \t]+$/i;
const PLAIN_WORD = /^["']?(?:[A-Z]?[a-z]+|[A-Z]+)[.,:!?)\]]*$/;
const NO_VALUE = /^["']?(?:yes|no|true|false|none|null)[.,:!?)[\]{}]*$/i;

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
// The scheme bare and its credential in quotes: Authorization: Token "x".
const QUOTED_CREDENTIAL = new RegExp(
  String.raw`${BEFORE_HEADER}(?<head>${AUTHORIZATION}(?:\\*["'])?\]?[ \t]*[:=][ \t]*${SCHEME}[ \t]+(?<open>\\*["']))`
  + String.raw`(?<value>[A-Za-z0-9][^\s"'\\]*)(?=\k<open>)`, 'gi');
// What stands there and is no credential: a reference, a word of a sentence, a status code, code, an address.
const PLAIN_HEADER_WORDS = [
  new RegExp(String.raw`^${REFERENCE}[\\.,:;!?)\]}]*$`),
  /^(?:[A-Z]?[a-z]+|[A-Z]+|[0-9]{1,3})[.,:;!?)\]}]*$/,
  /^[a-z_]+(?:\.[a-z_]+)+\[?$|\(|:\/\//,
];
// The names of the cookies stay, and so do the attributes of Set-Cookie, an entry that is no pair and a sentence after
// "Cookie:". A value may stand in quotes; the rest of an entry behind it (name=John Smith) is stepped over.
const COOKIE_HEAD = new RegExp(
  String.raw`${BEFORE_HEADER}(?<set>Set-)?Cookie(?:\\*["'])?[ \t]*:[ \t]*(?:\\*["'])?`, 'gi');
const COOKIE_VALUE = String.raw`(?:${REFERENCE}(?=[\s;"'\\]|$)|[^\s;"'\\]*)`;
const COOKIE_ENTRY = new RegExp(String.raw`(?:(?<name>[ \t]*(?:(?!://)[^\s=;,"'\\])+=)`
  + String.raw`(?:(?<open>\\*")(?<quoted>${COOKIE_VALUE})\k<open>|(?<quote>"?)(?<bare>${COOKIE_VALUE})))?[^;\n"'\\]*(?<more>;)?`, 'y');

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

// JSON inside a line of a longer text, read as its grammar has it: in a list a value, in an object a name and a value; then
// a comma or a closing bracket. NaN and Infinity are how Python writes such a number, and *** without quotes is a value the
// text rule has masked. A string that the end of the line cuts off counts as far as it goes, without the rest of an escape.
// Only a bracket with a string, an object or a list behind it can hold a credential.
const JSON_BLANK = String.raw`[ \t\r]*`;
const JSON_STRING = String.raw`"[^"\\\x00-\x1f]*(?:\\(?:["\\/bfnrt]|u[0-9A-Fa-f]{4})[^"\\\x00-\x1f]*)*`;
const JSON_VALUE = String.raw`${JSON_BLANK}(?:(?<opens>[[{])|${JSON_STRING}(?:"|(?<cut>(?:\\(?:u[0-9A-Fa-f]{0,3})?)?(?=[\r\n]|$)))`
  + String.raw`|(?:true|false|null|${JSON_NUMBER})(?![A-Za-z0-9_.+-])|\*\*\*)`;
const JSON_ITEM: Readonly<Record<string, RegExp>> = {
  ']': new RegExp(JSON_VALUE, 'y'),
  '}': new RegExp(`${JSON_BLANK}${JSON_STRING}"${JSON_BLANK}:${JSON_VALUE}`, 'y'),
};
const JSON_NEXT = new RegExp(String.raw`${JSON_BLANK}([,\]}])`, 'y');
const NO_JSON_BEHIND = new RegExp(String.raw`${JSON_BLANK}[^\s,\]}]`, 'y');
const JSON_START = new RegExp(String.raw`\{(?=${JSON_BLANK}")|\[(?=${JSON_BLANK}["[{])`, 'g');

// An object that a program prints in another way than as JSON on one line: as a Python dictionary, as JSON in escaped
// quotes, over several lines, or with a raw tab in a string. What it holds is read loosely (a comma may stand behind the
// last member, two strings behind each other are one, a value may be a call such as PosixPath('/x')), and masked in its
// place, so everything around a value and the number of the lines stay. A line end may be written as \n.
const PRINTED_BLANK = String.raw`(?:[ \t\r\n]|\\+[nrt])*`;
const PRINTED_OBJECT = new RegExp(String.raw`\{(?=${PRINTED_BLANK}\\*["'])`, 'g');
const PRINTED_PART = new RegExp(
  String.raw`(?<blank>${PRINTED_BLANK})(?:(?<mark>[[{(\])},:])|(?:[A-Za-z]{1,2}|\*\*\*)?(?<slashes>\\*)(?<quote>["'])`
  + String.raw`|(?<word><[^<>"'\n]*(?:'[^'\n]*'[^<>"'\n]*)*>|[^\s\\"'[\]{}(),:]+)(?<call>[([])?)`, 'y');
const PRINTED_NUMBER_START = /^[+-]?\.?[0-9]/;
// The names in front of the values that are no mask yet, wherever the quotes of the text pair up. A string that goes on
// behind a mask ('***' 'x') is none: Python prints a long text in pieces, of which the text rule masks the first.
const PRINTED_NAME = new RegExp(String.raw`(?=(["'])([^"'\\\n]*)\\*\1${PRINTED_BLANK}:`
  + String.raw`(?!${PRINTED_BLANK}(?:\\*["']\*\*\*\\*["'](?!${PRINTED_BLANK}\\*["'])|\*\*\*(?!["'(]))))["']`, 'g');
const PRINTED_CLOSERS: Readonly<Record<string, string>> = { '[': ']', '{': '}', '(': ')' };
// The first line of a log may be one in the middle of such an object, whose beginning is on the page before.
const PRINTED_MEMBER = new RegExp(String.raw`^${PRINTED_BLANK}(?:"[^"\\\n]*"|'[^'\\\n]*')[ \t]*:`);

// The same objects as other languages print them, whose names stand without quotes: Node ({ name: 'API_KEY', value: 'x' }),
// Java ({name=API_KEY, value=x}, EnvVar[name=API_KEY, value=x]) and the classes of Python (EnvVar(name='API_KEY',
// value='x')); and the pairs of a list ([('name', 'API_KEY'), ('value', 'x')], [('API_KEY', 'x')]). A value without quotes
// goes up to a comma, a bracket or the end of its line.
const LOOSE_NAME = String.raw`[A-Za-z_$][\w$.-]*`;
const TEXT_PREFIX = String.raw`(?:[bBuUrR]{1,2})?`;
const PAIR_START = String.raw`\(${PRINTED_BLANK}${TEXT_PREFIX}\\*`;
const LOOSE_OBJECT = new RegExp(String.raw`[({[](?=${PRINTED_BLANK}${LOOSE_NAME}[ \t]*=(?![=>]))`
  + String.raw`|\{(?=${PRINTED_BLANK}(?:${LOOSE_NAME}[ \t]*:|\\*["']))|[([](?=${PRINTED_BLANK}${PAIR_START}["'])`, 'g');
const LOOSE_MEMBER = new RegExp(String.raw`${PRINTED_BLANK}(${LOOSE_NAME})[ \t]*(:|=(?![=>]))`, 'y');
const LOOSE_PART = new RegExp(
  String.raw`(?<blank>${PRINTED_BLANK})(?:(?<mark>[[{(\])},:])|${TEXT_PREFIX}(?<slashes>\\*)(?<quote>["'${'`'}])`
  + String.raw`|(?<word>[^\s,()[\]{}"'${'`'}\\](?:[^\n,()[\]{}]*[^\s,()[\]{}])?)(?<call>[([{])?)`, 'y');
// The names that may have a credential behind them: in an object, and as the first of two texts.
const LOOSE_NAMES = [
  new RegExp(String.raw`[({[,]${PRINTED_BLANK}(?<name>${LOOSE_NAME})[ \t]*(?::|=(?![=>]))`, 'g'),
  new RegExp(String.raw`${PAIR_START}(["'])(?<name>[^"'\\\n]*)\\*\1${PRINTED_BLANK},`, 'g'),
];
// A line end in what PRINTED_BLANK reads, real or written as \n.
const LINE_END_IN_BLANK = /[\nn]/;
const NO_VALUE_WORD = /^(?:true|false|null|none|undefined)$/i;

// The brackets of a JSON text and of the JSON texts inside it count together (parseContainer allows a text as many).
const JSON_MAX_DEPTH = 100;

// A text that holds no secret whatever the rules are: one word shorter than any token known by its shape, or no letter and
// no digit (and no brackets that may be nested too deep to read). Most texts of a JSON object are, and the rules take
// their time over each.
const NOTHING_TO_HIDE = /^(?:[\w.-]{0,14}|[^\w[{]*|[^\w[\]{}]*[[{][^\w[\]{}]*)$/;

/**
 * A text value as a reader without the right to its credentials sees it; JSON text is masked member by member, and reads
 * `***` as a whole when it names a member twice and holds a credential: written anew it would lose a member. `levels` is
 * given for a text inside a JSON text only: how many brackets deep it may still be. JSON that needs more reads `***`. Of a
 * JSON object inside another text, or a Python dictionary, only a name/value pair is read as well: the text rule knows
 * `"api_key": "x"` by itself, and `{"key": "gene_id"}` in a script is data.
 */
export function redactSecretText(text: string, levels?: number): string {
  return maskedValueText(text, levels, false);
}

/** The text of a log masked: an object or a list inside a line, or printed over several, is read member by member. */
export function redactLogText(text: string): string {
  if (!text.includes('{') || parseContainer(text)) return maskedValueText(text, undefined, true);
  const masked = maskJsonInside(text, json => redactSecretText(json));
  // A text that comes back as it was has been read by the text rule, and every JSON object in it by both.
  return masked === text ? maskPrinted(text, true) : maskedValueText(masked, undefined, true);
}

/** `redactSecretText`; `everyMember` says that a printed object in the text is read by the name rule in full. */
function maskedValueText(text: string, levels: number | undefined, everyMember: boolean): string {
  if (NOTHING_TO_HIDE.test(text)) return text;
  const parsed = parseContainer(text);
  if (levels !== undefined && (parsed ? isNestedDeeper(parsed, levels) : isJson(text))) return REDACTED;
  if (!parsed) {
    const shown = maskJsonInside(text, maskPairsOfJson);
    // A text that comes back as it was has been read by the text rule there, which found nothing in it. The printed
    // objects last: what is hidden there comes on top of what the other rules hide, and takes nothing from them.
    return maskPrinted(shown !== text || !text.includes('{') ? maskText(shown) : shown, everyMember);
  }
  const every = readEveryMember(text);
  const masked = JSON.stringify(redactInlineSecrets(redactSecrets(every ?? parsed), levels ?? JSON_MAX_DEPTH));
  if (every) return masked === JSON.stringify(every) && maskText(text) === text ? text : REDACTED;
  return masked === JSON.stringify(parsed) ? text : masked;
}

/**
 * A JSON text (one that parseContainer reads) with every member of its objects, or undefined when no object in it names
 * a member twice. JSON.parse keeps the last member of a name only, so nothing would look at the one in front of it. An
 * object that names a member twice is read as a list with one object for each member, which also holds the first name of
 * the object that makes its `value` a secret.
 */
export function readEveryMember(text: string): object | undefined {
  const names: string[] = [];
  // Each member goes by its number, so that none takes the place of another one.
  const numbered = text.replace(/("[^"\\]*(?:\\.[^"\\]*)*")(\s*:)?/g, (written, name: string, colon?: string) => (
    colon ? `"${names.push(JSON.parse(name) as string) - 1}":` : written));
  if (new Set(names).size === names.length) return undefined;
  let namedTwice = false;
  const read = (value: unknown): unknown => {
    if (Array.isArray(value)) return value.map(read);
    if (!value || typeof value !== 'object') return value;
    const members = Object.entries(value).map(([number, item]) => [names[Number(number)], read(item)] as const);
    if (new Set(members.map(([name]) => name)).size === members.length) return Object.fromEntries(members);
    namedTwice = true;
    const pairName = members.find(([name, item]) => namesASecret(name, item));
    return members.map(member => Object.fromEntries(pairName ? [pairName, member] : [member]));
  };
  const every = read(JSON.parse(numbered)) as object;
  return namedTwice ? every : undefined;
}

/** Whether a member names what the `value` beside it is, by the name of a secret: {"name": "API_KEY", "value": "x"}. */
function namesASecret(name: string, item: unknown): boolean {
  return /^(?:name|key)$/i.test(name) && typeof item === 'string' && isSecretKey(item);
}

/**
 * A text with each JSON object or list that stands inside one of its lines as `mask` leaves it. Everything around the JSON
 * stays as it is, and so does JSON that `mask` leaves alone. An object that is cut off, by the end of the line or by
 * something that is no JSON, is read up to its last whole value, and what is missing there is missing in the answer. A list
 * that does not close may as well be a bracket of the text ("[ 12 %"): what stands in it is read by itself.
 */
function maskJsonInside(given: string, mask: (json: string) => string): string {
  // A list without an object holds nothing that the rules for any text do not see.
  if (!given.includes('{')) return given;
  // The text rule reads the text first, because masking JSON may take away what it goes by. A string that ends too early, at
  // a quote nobody escaped ({"auth":"password="x""}), would become "***" together with the word that tells what stands
  // behind it, and a text cut off in front of a printed argument list may hide the bracket and the quote that it begins with.
  const text = maskText(given);
  let masked = '';
  let copied = 0;
  let position = 0;
  // The brackets a reading came by, which would read the same again. That bounds how often a part of the text is read: once
  // more for what stands in a list that does not close, and as often from a bracket inside a string, where the quotes pair
  // up the other way round.
  const read = new Set<number>();
  for (let opening = matchAt(JSON_START, text, 0); opening; opening = matchAt(JSON_START, text, position)) {
    const start = opening.index;
    position = start + 1;
    if (read.has(start)) continue;
    const { brackets, ...found } = jsonFrom(text, start);
    let { end, missing } = found;
    for (const bracket of brackets) read.add(bracket);
    if (missing && text[end - 1] === '"' && matchAt(NO_JSON_BEHIND, text, end)) {
      // The last string may have ended too early as well, at the quote of an object it holds ("a {"name":"b"}"): a bracket
      // in front of that quote stays, and is read next.
      const inside = text.slice(start, end - 1);
      const opens = lengthWithout(inside, '[{ \t');
      if (inside.slice(opens).includes('{')) [end, missing] = [start + opens, `"${missing}`];
    }
    let json = text.slice(start, end) + missing;
    if (!json.includes('{')) continue;
    // JSON.parse reads neither NaN nor Infinity nor a mask without quotes: they are handed on as texts.
    if (/NaN|Infinity|\*\*\*/.test(json)) {
      json = json.replace(/("[^"\\]*(?:\\.[^"\\]*)*")|NaN|-?Infinity|\*\*\*/g, (word: string, quoted?: string) => quoted ?? `"${word}"`);
    }
    const shown = mask(json);
    if (shown === json) continue;
    masked += text.slice(copied, start) + (shown.endsWith(missing) ? shown.slice(0, shown.length - missing.length) : shown);
    copied = end;
    position = end;
  }
  return masked + text.slice(copied);
}

/**
 * How far a text is JSON from the bracket at `start` on: where its last whole value ends (`start` where it has none or is a
 * list that does not close), what closes the brackets, and a string cut off, that are open there, and where the brackets
 * stand that need no other reading.
 */
function jsonFrom(text: string, start: number): { end: number; missing: string; brackets: number[] } {
  const closerOf = (opens: string) => (opens === '[' ? ']' : '}');
  const closers = [closerOf(text[start])];
  // Where the brackets stand that are open, and where all of them do.
  const opened = [start];
  const brackets = [start];
  let end = start;
  let position = start + 1;
  let quote = '';
  // How many of the brackets are open behind the last whole value.
  let depth = 0;
  for (;;) {
    const item = matchAt(JSON_ITEM[closers[closers.length - 1]], text, position);
    if (!item) break;
    const { opens, cut } = item.groups as Groups;
    position = item.index + item[0].length;
    if (opens !== undefined) {
      closers.push(closerOf(opens));
      opened.push(position - 1);
      brackets.push(position - 1);
    } else if (cut !== undefined) {
      [end, depth, quote] = [position - cut.length, closers.length, '"'];
      break;
    } else {
      [end, depth] = [position, closers.length];
    }
    let following = matchAt(JSON_NEXT, text, position);
    // Behind an opening bracket its first member comes next.
    if (opens !== undefined && following?.[1] !== closers[closers.length - 1]) continue;
    while (following && following[1] === closers[closers.length - 1]) {
      closers.pop();
      opened.pop();
      position = following.index + following[0].length;
      [end, depth] = [position, closers.length];
      if (!closers.length) return { end, missing: '', brackets };
      following = matchAt(JSON_NEXT, text, position);
    }
    if (following?.[1] !== ',') break;
    position = following.index + following[0].length;
  }
  if (closers[0] === ']') {
    const lists = closers.indexOf('}');
    return { end: start, missing: '', brackets: lists < 0 ? opened : opened.slice(0, lists) };
  }
  return { end, missing: quote + closers.slice(0, depth).reverse().join(''), brackets };
}

/** A JSON text with only the values of its name/value pairs masked whose name is a secret's. */
function maskPairsOfJson(text: string): string {
  const parsed = parseContainer(text);
  if (!parsed) return text;
  const every = readEveryMember(text);
  const masked = JSON.stringify(maskPairs(every ?? parsed));
  if (masked === JSON.stringify(every ?? parsed)) return text;
  return every ? REDACTED : masked;
}

function maskPairs(value: unknown): unknown {
  if (Array.isArray(value)) return value.map(maskPairs);
  if (!value || typeof value !== 'object') return value;
  const members = Object.entries(value);
  const isPair = members.some(([name, item]) => namesASecret(name, item));
  return Object.fromEntries(members.map(([name, item]) => (
    [name, isPair && name.toLowerCase() === 'value' && mayBeACredential(item) ? REDACTED : maskPairs(item)])));
}

type Hides = '' | 'text' | 'whole' | 'inside';
/**
 * Where a value stands in a printed text, the places of what stands in it (by name in an object, in their order in a list),
 * and what a mask may take the place of: the text of a string, whose quotes stay, a number, an object or a list, or only
 * what stands in it (a call). A true, a None and code hide nothing.
 */
interface Place { start: number; end: number; hides: Hides; inside?: Readonly<Record<string, Place>> | readonly Place[] }
/** An object, a list or the arguments of a call that is read: `last` is a name itself when a colon follows it. */
interface Bracket {
  closer: string; start: number; hides: Hides;
  members: [name: string, value: unknown, place: Place][];
  name?: string;
  last?: [value: unknown, place: Place];
}

/** A text with the credentials of the objects printed in it masked, whichever language printed them. */
function maskPrinted(text: string, everyMember: boolean): string {
  return maskLooseObjects(maskPrintedObjects(text, everyMember), everyMember);
}

/** A part of a text to mask, and the quotes the mask gets. */
interface Found { start: number; end: number; quote: string }

/**
 * A text with the credentials of the objects printed in it masked in their places. `everyMember` reads them by the name rule
 * in full, as the lines of a log are read. Of any other text only the value beside a secret's name is hidden, and only where
 * it is one: `str(key)` in a script is code.
 */
function maskPrintedObjects(text: string, everyMember: boolean): string {
  const starts = Array.from(text.matchAll(PRINTED_OBJECT), opening => opening.index);
  if (everyMember && PRINTED_MEMBER.test(text)) starts.unshift(-1);
  if (!starts.length) return text;
  // Most objects name no secret, and in JSON on one line it is hidden already. Behind the last name of one nothing is left
  // to find.
  const names = new Map(Array.from(text.matchAll(PRINTED_NAME), ({ 2: name, index }) => [name, index]));
  let lastName = -1;
  for (const [name, at] of names) {
    if (at > lastName && (name.toLowerCase() === 'value' || (everyMember && (isSecretKey(name) || holdsMembers(name))))) lastName = at;
  }
  const found: Found[] = [];
  // The objects a reading came by, which would read the same again. The others begin inside a string of it, where the
  // quotes pair up in another way, so that a part of the text is read a few times at most.
  const read = new Set<number>();
  // Where the word ends that an object begins in. A text shortened by Python has many that do not close in their word
  // (<Job {'id': 1, ...>), and each would be read to the end of the text.
  const limits = new Map<number, number>();
  for (const start of starts) {
    if (read.has(start)) continue;
    if (start >= lastName) break;
    const { value, place, quote } = readPrinted(text.slice(0, limits.get(start)), start, everyMember, read, limits);
    for (const { start: from, end, hides } of hiddenPlaces(value, everyMember ? redactSecrets(value) : maskPairs(value), place)) {
      found.push({ start: from, end, quote: hides === 'text' ? '' : quote });
    }
  }
  return withMasks(text, found);
}

/** A text with a mask in the place of each part that was found. */
function withMasks(text: string, found: Found[]): string {
  if (!found.length) return text;
  let masked = '';
  let copied = 0;
  const hidden: Found[] = [];
  for (const next of found.sort((one, other) => one.start - other.start || one.end - other.end)) {
    const before = hidden[hidden.length - 1];
    if (before && next.start < before.end) before.end = Math.max(before.end, next.end);
    else hidden.push(next);
  }
  for (const { start, end, quote } of hidden) {
    // As many lines as before, so that each line of a log keeps its place.
    const lines = `\n${REDACTED}`.repeat(text.slice(start, end).split('\n').length - 1);
    masked += text.slice(copied, start) + quote + REDACTED + quote + lines;
    copied = end;
  }
  return masked + text.slice(copied);
}

/** The places to mask of the values that differ between `value` and its masked copy. */
function hiddenPlaces(value: unknown, masked: unknown, place: Place): Place[] {
  const { inside } = place;
  if (inside && masked && typeof masked === 'object' && Array.isArray(inside) === Array.isArray(masked)) {
    const [items, maskedItems] = [value, masked] as Record<string, unknown>[];
    return Object.entries(inside).flatMap(([name, item]) => hiddenPlaces(items[name], maskedItems[name], item as Place));
  }
  return masked === value ? [] : placesToMask(place);
}

function placesToMask(place: Place): Place[] {
  if (place.hides === 'inside') return Object.values(place.inside ?? {}).flatMap(placesToMask);
  return place.hides ? [place] : [];
}

/**
 * The object at the bracket at `start`, up to its end or to where it can be read no further, its place and its quotes. A
 * string and a mask are themselves, a number is 1 and any other word null: only a text and a number can be a credential.
 * `calls` says that one may stand in a call. The objects it comes by are added to `read`, and those that begin inside a word
 * to `limits`, with the end of the word: the text for an object ends at its limit.
 */
function readPrinted(
  text: string, start: number, calls: boolean, read: Set<number>, limits: Map<number, number>,
): { value: unknown; place: Place; quote: string } {
  const brackets: Bracket[] = [{ closer: '}', start, hides: 'whole', members: [] }];
  read.add(start);
  let position = start + 1;
  let quote = '';
  // How the texts around the object write a backslash of it.
  let backslashes = 1;
  const endLast = (end: number) => {
    const [value, place] = ended(brackets.pop() as Bracket, end);
    if (brackets.length) brackets[brackets.length - 1].last = [value, place];
    return { value, place, quote: quote || '"' };
  };
  for (let part = matchAt(PRINTED_PART, text, position); part; part = matchAt(PRINTED_PART, text, position)) {
    const bracket = brackets[brackets.length - 1];
    const { blank = '', mark, word, call, slashes = '', quote: opening = '' } = part.groups as Groups;
    let end = part.index + part[0].length;
    if (word?.includes('{')) {
      const wordEnd = end - (call?.length ?? 0);
      for (let at = word.indexOf('{'); at >= 0; at = word.indexOf('{', at + 1)) limits.set(wordEnd - word.length + at, wordEnd);
    }
    const beginsAValue = mark === undefined || mark in PRINTED_CLOSERS;
    // A mask without quotes may have taken the comma behind it along.
    if (beginsAValue && bracket.last?.[0] === REDACTED && !bracket.last[1].hides) endMember(bracket);
    if (mark === ',') {
      endMember(bracket);
    } else if (mark === ':') {
      if (bracket.closer !== '}' || !bracket.last || bracket.name !== undefined) break;
      const place = bracket.last[1];
      bracket.name = place.inside ? '' : text.slice(place.start, place.end);
      bracket.last = undefined;
    } else if (mark === bracket.closer) {
      const whole = endLast(end);
      if (!brackets.length) return whole;
    } else if (mark || call) {
      if (!beginsAValue || bracket.last || brackets.length === JSON_MAX_DEPTH) break;
      if (mark === '{') read.add(end - 1);
      const hides = mark ? 'whole' : calls && call === '(' ? 'inside' : '';
      brackets.push({ closer: PRINTED_CLOSERS[text[end - 1]], start: end - 1 - (word?.length ?? 0), hides, members: [] });
    } else if (word !== undefined) {
      // The name of an argument: EnvVar(name='API_KEY').
      if (!word.endsWith('=') || bracket.closer !== ')') {
        if (bracket.last) break;
        const isNumber = PRINTED_NUMBER_START.test(word);
        bracket.last = [isNumber ? 1 : word === REDACTED ? REDACTED : null, { start: end - word.length, end, hides: isNumber ? 'whole' : '' }];
      }
    } else {
      if (!quote) {
        quote = slashes + opening;
        // A line end written as \n says it too, also where the texts around have quotes of the other kind.
        const lineEnd = /\\+/.exec(blank);
        backslashes = lineEnd ? 2 * lineEnd[0].length : slashes.length + 1;
      }
      // Another run of backslashes belongs to a text around this one, or to one inside it.
      if (slashes.length !== quote.length - 1 || backslashes & (backslashes - 1) || backslashes > 32) break;
      const string = matchAt(printedString(opening, slashes.length, backslashes), text, end) as RegExpExecArray;
      const { inside = '', end: closing } = string.groups as Groups;
      const [before, place] = bracket.last ?? [''];
      if (typeof before !== 'string') break;
      const value = before + unescaped(inside, backslashes);
      const hides = closing === undefined && value.startsWith(REDACTED) ? '' : 'text';
      bracket.last = [value, { start: place?.start ?? end, end: end + inside.length, hides }];
      end += string[0].length;
      if (closing === undefined) {
        position = end;
        break;
      }
    }
    position = end;
  }
  while (brackets.length > 1) endLast(position);
  return endLast(position);
}

function endMember(bracket: Bracket): void {
  // An item of a set has no name.
  if (bracket.last) bracket.members.push([bracket.name ?? '', ...bracket.last]);
  bracket.name = bracket.last = undefined;
}

/** What a bracket holds that ends at `end`, and its place. */
function ended(bracket: Bracket, end: number): [value: unknown, place: Place] {
  endMember(bracket);
  const { closer, start, hides, members } = bracket;
  const placed = (value: unknown, inside: Place['inside']): [unknown, Place] => [value, { start, end, hides, inside }];
  if (closer !== '}') return placed(members.map(([, value]) => value), members.map(([, , place]) => place));
  const valuesOf = (some: Bracket['members']) => Object.fromEntries(some.map(([name, value]) => [name, value]));
  const placesOf = (some: Bracket['members']) => Object.fromEntries(some.map(([name, , place]) => [name, place]));
  if (new Set(members.map(([name]) => name)).size === members.length) return placed(valuesOf(members), placesOf(members));
  // A name that stands twice: one object for each member, as in readEveryMember.
  const named = members.find(([name, value]) => namesASecret(name, value));
  const pairs = members.map(member => (named ? [named, member] : [member]));
  return placed(pairs.map(valuesOf), pairs.map(pair => ({ start: 0, end: 0, hides: '', inside: placesOf(pair) })));
}

/**
 * A value of an object without quotes: its text if it is one, the places of the credentials it may hold, and the pair it is.
 * A word is code, a true or the value of a Java object, and a group what stands in a bracket.
 */
interface Loose {
  text?: string;
  places: Found[];
  pair?: [name: string, value: Loose];
  kind: 'text' | 'number' | 'word' | 'group';
}
/** An object, a list, a pair or the arguments of a call in such a text: `sets` is how it sets the values of its names. */
interface LooseBracket {
  opens: string; isCall: boolean; members: [name: string | undefined, value: Loose][];
  name?: string;
  sets?: string;
  last?: Loose;
}

const namedInText = new Map<string, boolean>();

/** Whether the text rule hides what stands behind a name in a dictionary. */
function isNamedInText(name: string): boolean {
  let hides = namedInText.get(name);
  if (hides === undefined) {
    const member = `"${name}": "aaaa1111"`;
    hides = maskText(member) !== member;
    if (namedInText.size < 4096) namedInText.set(name, hides);
  }
  return hides;
}

/**
 * maskPrintedObjects for objects whose names stand without quotes, and for lists of pairs. Outside a log a value without
 * quotes counts only in an object of Java: `EnvVar(name=API_KEY, value=key)` is code.
 */
function maskLooseObjects(text: string, everyMember: boolean): string {
  let lastName = -1;
  for (const names of LOOSE_NAMES) {
    for (const { index, 0: { length }, groups } of text.matchAll(names)) {
      const name = groups?.name ?? '';
      if (name.toLowerCase() === 'value' || isSecretKey(name)) lastName = Math.max(lastName, index + length);
    }
  }
  const found: Found[] = [];
  // As in maskPrintedObjects: what a reading came by would read the same again.
  const read = new Set<number>();
  if (lastName >= 0) {
    for (const { index: start } of text.matchAll(LOOSE_OBJECT)) {
      if (start >= lastName) break;
      if (!read.has(start)) readLoose(text, start, everyMember, read, found);
    }
  }
  return withMasks(text, found);
}

/**
 * Reads the object at the bracket at `start` up to its end, or to where it can be read no further. The places of the
 * credentials in it are added to `found`, and the brackets it comes by to `read`.
 */
function readLoose(text: string, start: number, everyMember: boolean, read: Set<number>, found: Found[]): void {
  const brackets: LooseBracket[] = [{ opens: text[start], isCall: false, members: [] }];
  read.add(start);
  let position = start + 1;
  let quote = '';
  let backslashes = 1;
  const endLast = () => {
    const value = endedLoose(brackets.pop() as LooseBracket, everyMember, found);
    if (brackets.length) addLoose(brackets[brackets.length - 1], value);
  };
  while (brackets.length) {
    const bracket = brackets[brackets.length - 1];
    const { last, sets } = bracket;
    const member = bracket.name === undefined && !last ? matchAt(LOOSE_MEMBER, text, position) : null;
    if (member) {
      [, bracket.name, bracket.sets] = member;
      position += member[0].length;
      continue;
    }
    const part = matchAt(LOOSE_PART, text, position);
    if (!part) break;
    const { blank = '', mark, word, call, slashes = '', quote: opening = '' } = part.groups as Groups;
    position += part[0].length;
    const opens = call ?? mark ?? '';
    if (mark === ',') {
      endLooseMember(bracket);
    } else if (mark === ':') {
      // The name of a member in quotes: { 'x-y': 1, name: 'API_KEY' }.
      if (bracket.opens !== '{' || last?.text === undefined || bracket.name !== undefined) break;
      [bracket.name, bracket.sets, bracket.last] = [last.text, ':', undefined];
    } else if (mark !== undefined && mark === PRINTED_CLOSERS[bracket.opens]) {
      endLast();
    } else if (opens in PRINTED_CLOSERS) {
      if (brackets.length === JSON_MAX_DEPTH || !mayGoOn(last, sets, 'group', blank)) break;
      read.add(position - 1);
      brackets.push({ opens, isCall: call !== undefined, members: [] });
    } else if (mark !== undefined) {
      break;
    } else if (word !== undefined) {
      // Between two pieces of a text in Node.
      if (word === '+' && last?.kind === 'text') continue;
      if (!mayGoOn(last, sets, 'word', blank)) break;
      // On a line of its own it is no part of the value in front of it.
      if (!last && bracket.name === undefined && LINE_END_IN_BLANK.test(blank)) bracket.sets = undefined;
      const isText = bracket.sets === '=' && (everyMember || bracket.opens === '{');
      const isNumber = PRINTED_NUMBER_START.test(word);
      const isValue = !NO_VALUE_WORD.test(word) && isCredential(word) && (isText || isNumber);
      addLoose(bracket, {
        text: isText ? word : undefined,
        places: isValue ? [{ start: position - word.length, end: position, quote: '' }] : [],
        kind: isNumber ? 'number' : 'word',
      });
    } else {
      if (!quote) {
        quote = slashes + opening;
        const lineEnd = /\\+/.exec(blank);
        backslashes = lineEnd ? 2 * lineEnd[0].length : slashes.length + 1;
      }
      if (slashes.length !== quote.length - 1 || backslashes & (backslashes - 1) || backslashes > 32) break;
      if (!mayGoOn(last, sets, 'text')) break;
      const string = matchAt(printedString(opening, slashes.length, backslashes), text, position) as RegExpExecArray;
      const { inside = '', end: closing } = string.groups as Groups;
      const shown = unescaped(inside, backslashes);
      const end = position + inside.length;
      addLoose(bracket, { text: shown, places: isCredential(shown) ? [{ start: position, end, quote: '' }] : [], kind: 'text' });
      position += string[0].length;
      if (closing === undefined) break;
    }
  }
  while (brackets.length) endLast();
}

/**
 * Whether a value of this kind can stand here: at the place of a value, or as the next piece of one. Without this limit an
 * object that never ends would be read to the end of the log.
 */
function mayGoOn(last: Loose | undefined, sets: string | undefined, kind: Loose['kind'], blank = ''): boolean {
  if (!last) return true;
  if (sets === '=' && !LINE_END_IN_BLANK.test(blank)) return kind !== 'text' || last.kind === 'text';
  return kind === last.kind && kind !== 'word';
}

/** What stands behind a value without a comma is part of it: 'a long text' 'in two pieces', Map(1) {...}. */
function addLoose(bracket: LooseBracket, value: Loose): void {
  const { last } = bracket;
  if (last) {
    // Only a short text is a name, and a long one in many pieces is not put together anew for each.
    if (last.text !== undefined && last.text.length <= 100) last.text = value.text === undefined ? undefined : last.text + value.text;
    for (const place of value.places) last.places.push(place);
    last.pair = undefined;
    last.kind = value.kind;
  } else {
    bracket.last = value;
  }
}

function endLooseMember(bracket: LooseBracket): void {
  const { opens, name, sets, last, members } = bracket;
  if (last && name === undefined && sets === '=' && opens !== '(' && members.length) {
    // A comma inside a value that stands without quotes: {name=API_KEY, value=a,b}.
    for (const place of last.places) members[members.length - 1][1].places.push(place);
  } else if (last) {
    members.push([name, last]);
  }
  bracket.name = bracket.last = undefined;
}

/** What a bracket holds as a value; the places of the credentials in it are added to `found`. */
function endedLoose(bracket: LooseBracket, everyMember: boolean, found: Found[]): Loose {
  endLooseMember(bracket);
  const { opens, isCall, members } = bracket;
  const named = members.map(([name, value]) => (name === undefined && value.pair) || [name, value] as const);
  const isPair = named.some(([name, value]) => name !== undefined && namesASecret(name, value.text));
  named.forEach(([name, { places, kind }], index) => {
    if (name === undefined) return;
    const ownName = members[index][0] !== undefined;
    // The text rule has read {password: 'x'}. In a log an object is read by the name rule in full, but for a count: a
    // bracket may stand alone in front of "pass: 12".
    const hides = (isPair && name.toLowerCase() === 'value')
      || (everyMember ? (!ownName || (opens === '{' && kind !== 'number')) && isSecretKey(name) : !ownName && isNamedInText(name));
    if (hides) for (const place of places) found.push(place);
  });
  const places = everyMember || !isCall ? members.flatMap(([, value]) => value.places) : [];
  const [first, second] = members;
  const isTwoTexts = opens === '(' && members.length === 2 && !isCall && first[0] === undefined && second[0] === undefined;
  const pair: Loose['pair'] = isTwoTexts && first[1].text !== undefined ? [first[1].text, second[1]] : undefined;
  return { places, pair, kind: 'group' };
}

const printedStrings = new Map<string, RegExp>();

/**
 * The inside of a string whose quotes stand behind `slashes` backslashes, and the quote that ends it. `one` is how many write
 * a backslash of the string: every text around it doubles them, and adds one in front of a quote of its own kind. Where \"
 * ends the string, \\\" is a quote in it and \\\\ a backslash. A shorter run ends the text around the string, and the string
 * is cut off there, as at the end of its line.
 */
function printedString(quote: string, slashes: number, one: number): RegExp {
  const key = `${slashes} ${one} ${quote}`;
  const known = printedStrings.get(key);
  if (known) return known;
  const escape = String.raw`(?:\\{${2 * one}}(?=\\{${slashes}})|\\{${one + slashes}}${quote}|\\{1,${3 * one}}(?![\\${quote}]))`;
  const pattern = new RegExp(String.raw`(?<inside>[^\\${quote}\n]*(?:${escape}[^\\${quote}\n]*)*)(?<end>\\{${slashes}}${quote})?`, 'y');
  printedStrings.set(key, pattern);
  return pattern;
}

/** The text of a string in which `one` backslashes write one. */
function unescaped(inside: string, one: number): string {
  let text = inside;
  if (text.includes('\\')) for (let depth = one; depth > 0; depth >>= 1) text = withoutEscapes(text);
  return text;
}

/** Whether the value of such a pair can be one: no yes or no, nothing empty and no variable. */
function mayBeACredential(value: unknown): boolean {
  return typeof value === 'string' ? isCredential(value) : value !== null && typeof value !== 'boolean';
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
    // The brackets of a list stay, whose end is not masked with its first item: {\"password\": [1, 2], \"a\": 1}.
    isNoSecret(name, value) || !isCredential(value) ? undefined : name + (/^[[(]+/.exec(value)?.[0] ?? '') + REDACTED
  )).replace(URL_TEXT, maskUrl);
  // Last, because these mask a whole word or header, and with it what the rules above go by.
  if (/authorization/i.test(masked)) {
    for (const quoted of QUOTED_AUTHORIZATIONS) masked = maskMatches(masked, quoted, maskQuotedAuthorization);
    masked = maskMatches(masked, QUOTED_CREDENTIAL, ({ head, value = '' }) => (isHeaderCredential(value) ? head + REDACTED : undefined));
    masked = maskMatches(masked, BARE_AUTHORIZATION, maskBareAuthorization);
  }
  if (/cookie/i.test(masked)) masked = maskCookies(masked);
  masked = maskProgramPasswords(masked);
  if (/pass|pwd/i.test(masked)) {
    masked = maskMatches(masked, QUOTED_PASS, ({ name, esc, quote, value = '' }) => (
      isPassword(value) ? `${name}${esc}${quote}${REDACTED}` : undefined));
    masked = maskMatches(masked, FORM_PASS, ({ mark = '', name, value = '', more }) => (
      (mark || more) && isPassword(value) ? mark + name + REDACTED : undefined));
  }
  return masked.includes('\n') ? maskNamedLines(masked) : masked;
}

/** Whether the value behind "pass" or "pwd" is one, where a user name, quotes or a form body say that it may be. */
function isPassword(value: string): boolean {
  return isCredential(value) && !NO_PASSWORD.test(value);
}

/** The lines "name: value" below each other in one column, and those of them that may hold a password. */
interface Run {
  column: number;
  namesAUser: boolean;
  /** Whether nothing stands behind its last name ("roles:"), so that a list below it may stand in the same column. */
  opensAList: boolean;
  passwords: [index: number, masked: string][];
}

const isBlank = (line: string) => /^[ \t\r]*$/.test(line);
const indentation = (line: string) => /^[ \t]*/.exec(line)?.[0].length ?? 0;

/** What stands in a line from `start` on, where it is one value, and the line with that value masked. */
function loneValue(line: string, start: number): { value: string; masked: string } | undefined {
  const { double, single, word } = matchAt(LONE_VALUE, line, start)?.groups ?? {};
  const value = double ?? single ?? word;
  if (value === undefined) return undefined;
  const begins = start + (word === undefined ? 1 : 0);
  return { value, masked: line.slice(0, begins) + REDACTED + line.slice(begins + value.length) };
}

/**
 * Masks the values that only the lines around them tell: a YAML block and a value on a line of its own below a secret's
 * name, and "pass" beside a user name. The lines are read once, from the first to the last.
 */
function maskNamedLines(text: string): string {
  const lines = text.split('\n');
  // Undefined where a line belongs to a block that is masked as a whole.
  const shown: (string | undefined)[] = [...lines];
  const mayNameAUser = /pass|pwd/i.test(text) && /user|login/i.test(text);
  // The runs that go on, each deeper than the one before it.
  const runs: Run[] = [];

  /** Masks the block, or the one value, below the name on line `index`. Returns the line to read on from. */
  const maskBelow = (index: number, { column = '', name = '', block }: Groups): number => {
    let first = 0;
    let last = 0;
    let below = index + 1;
    for (; below < lines.length; below += 1) {
      if (isBlank(lines[below])) continue;
      if (indentation(lines[below]) <= column.length || (first && block === undefined)) break;
      first ||= below;
      last = below;
    }
    if (!first) {
      // A value can also stand in the name's own column, which no indentation sets apart: "password:" with the
      // password flush left on the next line. Only a line that is a value of its own counts.
      if (block === undefined && below < lines.length && indentation(lines[below]) === column.length) {
        maskLoneValue(below, name, false, true);
      }
      return index + 1;
    }
    const line = lines[first];
    const start = indentation(line);
    const holdsOne = PASS_NAME.test(name) ? isPassword : isCredential;
    if (block !== undefined) {
      const value = lines.slice(first, last + 1).join('\n');
      if (holdsOne(value.slice(start, lengthWithout(value, ' \t\r\n')))) {
        shown[first] = line.slice(0, start) + REDACTED + (line.endsWith('\r') ? '\r' : '');
        shown.fill(undefined, first + 1, last + 1);
      }
      return last + 1;
    }
    // Another line as deep as this one is a value of more than one line, or no value; and so is a list, an object, an
    // alias, a tag, a block or an option.
    const goesOn = below < lines.length && indentation(lines[below]) > column.length;
    maskLoneValue(first, name, goesOn, false);
    return index + 1;
  };

  /** Masks the one value on line `below`, which stands under the name on the line above it. */
  const maskLoneValue = (below: number, name: string, goesOn: boolean, ownColumn: boolean) => {
    const line = lines[below];
    const start = indentation(line);
    if (goesOn || /[#[{&*!|>-]/.test(line[start])) return;
    const lone = loneValue(line, start);
    if (!lone) return;
    // In the name's own column the next setting may stand, which is no value of the one above it: "host: example.org" is no
    // single word, and HOST=example.org a variable. "hunter2:extra" may be either a setting without its blank or a
    // password, and is hidden.
    if (ownColumn && matchAt(VARIABLE_LINE, line, start)) return;
    const holdsOne = PASS_NAME.test(name) ? isPassword : isCredential;
    if (!lone.value.endsWith(':') && !isNoSecret(`${name}: `, lone.value) && holdsOne(lone.value)) shown[below] = lone.masked;
  };

  /** Ends the runs that stand deeper than `column`: what follows does not belong to them. */
  const endRuns = (column: number) => {
    while (runs.length && runs[runs.length - 1].column > column) {
      const run = runs.pop();
      if (run?.namesAUser) for (const [index, masked] of run.passwords) shown[index] = masked;
    }
  };

  /** Takes a line into the run it belongs to, and ends the runs that end with it. */
  const readPair = (index: number, line: string, hasAValue: boolean) => {
    if (isBlank(line)) {
      endRuns(-1);
      return;
    }
    const start = indentation(line);
    if (line[start] === '#') return;
    const pair = PAIR_LINE.exec(line)?.groups;
    // A deeper line, a list or a text below one of the names of a run, does not end it.
    endRuns(start);
    // Nor does an item of a list that YAML lets stand in the column of the name above it.
    const last = runs[runs.length - 1];
    const isItem = line[start] === '-' && isBlank(line.slice(start + 1, start + 2)) && last?.column === start && last.opensAList;
    if ((!pair || line[start] === '-') && !isItem) endRuns(start - 1);
    if (!pair) return;
    const column = pair.column.length;
    endRuns(column);
    if (!runs.length || runs[runs.length - 1].column < column) runs.push({ column, namesAUser: false, opensAList: false, passwords: [] });
    const run = runs[runs.length - 1];
    const isEmpty = isBlank(pair.value) || pair.value.startsWith('#');
    run.opensAList = isEmpty && /:[ \t]*$/.test(line.slice(0, line.length - pair.value.length));
    if (USER_NAME_LINE.test(pair.name) && !isEmpty) run.namesAUser = true;
    else if (PASS_NAME.test(pair.name) && hasAValue) {
      const lone = loneValue(line, line.length - pair.value.length);
      if (lone && isPassword(lone.value)) run.passwords.push([index, lone.masked]);
    }
  };

  let readFrom = 0;
  lines.forEach((line, index) => {
    if (index < readFrom) return;
    const named = line.includes(':') ? NAMED_LINE.exec(line)?.groups : undefined;
    if (named) readFrom = maskBelow(index, named);
    if (mayNameAUser) readPair(index, line, !named);
  });
  endRuns(-1);
  return shown.filter(line => line !== undefined).join('\n');
}

/** Masks what stands after a secret's name. */
function maskNamedValues(text: string): string {
  return NAMED_VALUES.reduce((masked, named) => maskMatches(masked, named, ({ name = '', value = '', escaped, esc, quote }) => {
    if (isNoSecret(name, escaped ?? value)) return undefined;
    // A command substitution may hold a credential itself: $(get --token x).
    if (escaped !== undefined && !isCredential(escaped) && maskNamedValues(escaped) === escaped) return undefined;
    // What stands behind a number is still read by its members (JSON_VALUE takes the mask for a value).
    if (MEMBER_NAME_END.test(name)) {
      if (BETWEEN_TEXTS.test(value)) return name + value.replace(PRINTED_NUMBERS, REDACTED);
      if (CALL.test(value)) return `${name}${REDACTED}(`;
    } else {
      const behind = BEHIND_A_TEXT.exec(escaped ?? value)?.groups;
      if (behind) return name + (escaped === undefined ? behind.quote : `${esc}${quote}`) + behind.between.replace(PRINTED_NUMBERS, REDACTED);
    }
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
  // A list of numbers in a printed object: {"Authorization": [1, 2], "a": 1}.
  if (/^[[(]/.test(word) && BETWEEN_TEXTS.test(word)) return word.replace(PRINTED_NUMBERS, REDACTED);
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

/** Masks the value of each cookie of a Cookie header, and the first one of Set-Cookie. */
function maskCookies(text: string): string {
  const heads: { start: number; end: number; set: boolean }[] = [];
  for (let head = matchAt(COOKIE_HEAD, text, 0); head; head = COOKIE_HEAD.exec(text)) {
    const { before = '', set } = head.groups as Groups;
    heads.push({ start: head.index + before.length, end: COOKIE_HEAD.lastIndex, set: set !== undefined });
    // The last character of a header may be the one in front of the next.
    COOKIE_HEAD.lastIndex -= 1;
  }
  let masked = '';
  let copied = 0;
  heads.forEach(({ end: position, set }, index) => {
    // The entries of a header end with its line, with the quote around it, or where the next header begins.
    const entries = text.slice(position, heads[index + 1]?.start);
    for (let entry = matchAt(COOKIE_ENTRY, entries, 0); entry; entry = COOKIE_ENTRY.exec(entries)) {
      const { name = '', open = '', quoted, quote = '', bare = '', more } = entry.groups as Groups;
      const value = quoted ?? bare;
      const start = position + entry.index + name.length + open.length + quote.length;
      if (isCredential(value)) {
        masked += text.slice(copied, start) + REDACTED;
        copied = start + value.length;
      }
      if (set || !more) break;
    }
  });
  return masked + text.slice(copied);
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
    if (!user || (user.groups?.escaped !== undefined && !isQuotedPassword(user.groups, text, CURL_USER.lastIndex))) continue;
    masked += text.slice(copied, flag.index) + maskEnd(user[0], user.slice(1));
    copied = CURL_USER.lastIndex;
    CURL_FLAG.lastIndex = copied;
  }
  return masked + text.slice(copied);
}

/**
 * Whether curl's value in escaped quotes, which ends at `end`, is a password. It is none where the quote that seems to
 * close it opens the password of sshpass: grep 'curl -u \"a:' f; sshpass -p \"x\" ssh h.
 */
function isQuotedPassword({ esc = '', quote = '', escaped = '' }: Groups, text: string, end: number): boolean {
  const behind = text.charAt(end + esc.length + quote.length);
  const opensAWord = behind !== '' && !`"' \t\r\n);&|`.includes(behind);
  if (opensAWord && escaped.slice(0, lengthWithout(escaped, ' \t')).endsWith('-p') && /\bsshpass\b/.test(escaped)) return false;
  return isCredential(escaped);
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
  return withoutEscapes(literal.slice(1, -1));
}

function withoutEscapes(text: string): string {
  return text.replace(/\\(?:x([0-9A-Fa-f]{2})|u([0-9A-Fa-f]{4})|U([0-9A-Fa-f]{8})|([^\n]))/g,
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
// In a log or a copied terminal also: the level or what the program does, a time or the number in a history, a tag or an
// environment in brackets, and a prompt (that of a folder, C:\Users\ada>, ends in front of its ">").
const BEFORE_A_LOGGED_COMMAND = new RegExp('^(?:debug|info|notice|warn|warning|error|critical|fatal|trace|running|executing'
  + String.raw`|launching|starting|calling|invoking|ps|[0-9][0-9:.,/tz+-]*|\[[^\n]*|[^\n]*[\])]|[^$\n][^\n]*[$#%>])$`, 'i');
const PROMPT_FOLDER = /^[A-Za-z]:\\[^\n]*$/;
// The prompt of zsh, the shell of macOS, has blanks in it: "ada@mac ~ %". In front of its "%" stand the name of the
// person, that of the computer and the folder, or only the first or the first two of them.
const PROMPT_PERSON = /^[A-Za-z_][A-Za-z0-9_.-]*(@[A-Za-z0-9_.-]+)?$/;
// A program by its Windows path, whose backslashes are no escapes.
const WINDOWS_PATH = /^(?:[A-Za-z]:|\.{1,2})(?:\\{1,2}[^\n\\"']+)+$/;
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
  let inBrackets = false;
  let word: Word = { start: 0, end: 0, quotedStart: -1, quotedEnd: -1 };
  const endWord = (partEnd: number, next: number) => {
    // Not the first word: (base) in a prompt opens in the same way.
    const end = inBrackets && words.length ? beforeClosingBrackets(script, word.start, partEnd) : partEnd;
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
      inBrackets = end === '(';
    }
  }
  endWord(script.length, script.length);
  endCommand(script.length);
}

/** Where a word of a command in brackets ends, without the brackets that close behind it. */
function beforeClosingBrackets(script: string, start: number, end: number): number {
  const written = script.slice(start, end);
  const word = written.slice(0, lengthWithout(written, '\0'));
  const kept = lengthWithout(word, ')');
  return kept === word.length ? end : start + kept + (word[kept - 1] === '\\' ? 1 : 0);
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
  // Whether a log word or a Windows path stands in front, which leaves open what a colon ends:
  // "INFO mysql started: docker login -p x".
  let inALog = false;
  // Where a prompt of several words ends.
  let promptEnds = 0;
  const values = words.map(({ start, end }) => wordValue(script.slice(start, end)));
  const startAnew = (goesOnInALog: boolean) => {
    [flags, login, program, findsFiles, htpasswd, expected] = [new Set<PasswordFlag>(), false, '', false, -1, ''];
    inALog = goesOnInALog;
  };
  const maskHtpasswd = (end: number) => {
    const password = htpasswd < 0 ? -1 : htpasswdPassword(values.slice(htpasswd, end));
    if (password >= 0) addPassword(text, script, words[htpasswd + password], 0, offset, found);
  };
  words.forEach((word, position) => {
    const value = values[position];
    const path = windowsPath(script.slice(word.start, word.end));
    const launched = LAUNCHER.test(program);
    // A log line names what follows: "Command failed: mysql -px".
    const namesWhatFollows = value.endsWith(':');
    if (namesWhatFollows && !launched && !takesAPassword(program)) {
      startAnew(false);
      return;
    }
    if (!program && position >= promptEnds) promptEnds = promptEnd(script, words, position);
    if (!program && (position < promptEnds || BEFORE_A_COMMAND.has(value) || standsBeforeALoggedCommand(script, word, value))) {
      startAnew(inALog || !BEFORE_A_COMMAND.has(value));
      return;
    }
    const valueOf = expected;
    expected = '';
    let shown = valueOf && maskExpected(value, valueOf);
    const flag = valueOf ? null : maskPasswordFlag(flags, login, value);
    if (flag) [shown, expected] = [flag.shown, flag.next];
    login ||= value === 'login';
    const typed = path || value;
    const mayBeProgram = /[/\\]bin[/\\]{1,4}[^/\\]+$/.test(typed)
      || ((path !== '' || !/[:=]/.test(value)) && !(findsFiles && /[/\\]/.test(typed)));
    if (program ? launched && mayBeProgram : !/^[A-Za-z_][A-Za-z0-9_]*=/.test(typed)) {
      const name = programName(typed);
      findsFiles ||= name === 'find';
      if (path && !program && name !== programName(value)) inALog = true;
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
    if (namesWhatFollows && inALog) {
      maskHtpasswd(position + 1);
      startAnew(false);
    }
  });
  maskHtpasswd(values.length);
}

/** Whether a program of this name takes a password on a flag of its own; the password of curl is maskCurlPasswords' to find. */
function takesAPassword(name: string): boolean {
  return name === 'htpasswd' || PASSWORD_FLAGS.slice(1).some(({ programs }) => programs.test(name));
}

/** Behind which word the prompt ends that begins with the word at `position`; `position` where none does. */
function promptEnd(script: string, words: Word[], position: number): number {
  const [first, ...others] = words.slice(position, position + 3).map(({ start, end }) => script.slice(start, end).replace(/\0/g, ''));
  const person = PROMPT_PERSON.exec(first);
  if (!person || !others.includes('%')) return position;
  if (person[1] === undefined) {
    // A word alone is a name unless it is the command: "docker % login -p x".
    const name = programName(first);
    return others[0] === '%' && !LAUNCHER.test(name) && !takesAPassword(name) ? position + 2 : position;
  }
  return others[0] === '%' || words[position + 1].quotedStart < 0 ? position + 2 + others.indexOf('%') : position;
}

function standsBeforeALoggedCommand(script: string, word: Word, value: string): boolean {
  // A word in quotes is a script to read, and 7z is no time.
  if (word.quotedStart >= 0 || takesAPassword(programName(value))) return false;
  return BEFORE_A_LOGGED_COMMAND.test(value) || (script[word.end] === '>' && PROMPT_FOLDER.test(script.slice(word.start, word.end)));
}

/** The word as it stands where it is a program by its Windows path, else an empty text. */
function windowsPath(word: string): string {
  const path = word.replace(/\0/g, '');
  if (!path.includes('\\') || /["']/.test(path)) return '';
  return /\.(?:exe|cmd|bat)$/i.test(path) || WINDOWS_PATH.test(path) ? path : '';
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
  const password = wordValue(written).slice(kept);
  if (!isCredential(password) && !(LETTER_OR_DIGIT.test(password) && hasTwoParts(written, kept))) return;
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
 * Whether what a word gives the program behind its first `kept` characters comes from two of its parts: a quoted text, or
 * the text between two of them. $PRE"x" reads like one variable and is a variable with a text behind it.
 */
function hasTwoParts(word: string, kept: number): boolean {
  let parts = 0;
  let seen = 0;
  let read = 0;
  // Whether the part before is a text without quotes, which goes on behind a backslash.
  let goesOn = false;
  const readBare = (length: number) => {
    seen += length;
    if (!length || seen <= kept || goesOn) return;
    parts += 1;
    goesOn = true;
  };
  for (const part of word.matchAll(WORD_PART)) {
    const groups = part.groups as Groups;
    const quoted = groups.double ?? groups.single ?? groups.escaped;
    readBare(part.index - read + (groups.character === undefined ? 0 : 1));
    read = part.index + part[0].length;
    if (quoted === undefined) continue;
    const { length } = partValue(groups).replace(/\0/g, '');
    seen += length;
    if (length && seen > kept) parts += 1;
    goesOn = false;
  }
  readBare(word.length - read);
  return parts > 1;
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
