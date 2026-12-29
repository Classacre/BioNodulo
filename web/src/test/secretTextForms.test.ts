import { readdirSync, readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { describe, expect, it } from 'vitest';
import { redactSecrets } from '../utils/redaction';
import { redactInlineSecrets, redactSecretText } from '../utils/secretText';

// The ways to write a credential in a command, a header, a request body or a URL that the text rule knows, with the
// texts beside them that must stay as they are. The backend and the website run the same forms against their copies
// (tests/contract/test_text_rule_forms.py, __tests__/mcp-text-rule-forms.test.ts there).

// SECRET stands for the credential, and for the mask where the text is read.
const IN_QUOTES = [
  String.raw`curl -d "{\"password\": \"SECRET\", \"user\": \"ada\"}" https://x`,
  String.raw`ssh h "curl -d \"{\\\"api_key\\\": \\\"SECRET\\\", \\\"n\\\": 1}\" https://x"`,
  String.raw`bash -c "tool --password \"SECRET\" --threads 4"`,
  String.raw`bash -c "DB_PASSWORD=\"SECRET\" tool"`,
  String.raw`bash -c "PWD=\"SECRET\" tool"`,
  String.raw`tool $'--token \'SECRET\' x'`,
  String.raw`bash -c "curl -u \"ada:SECRET\" https://x"`,
  String.raw`bash -c "curl --user=\"ada:SECRET\" https://x"`,
  String.raw`bash -c "sshpass -p \"SECRET\" ssh h"`,
  String.raw`tool --password \"SECRET`,
  String.raw`grep 'password=\"' conf; API_KEY="SECRET" tool`,
  String.raw`re.search('password: \"(.*)', s); api_key="SECRET"`,
  String.raw`awk -F'password=\"' '{print $2}' conf; API_KEY="SECRET" tool`,
  String.raw`cut -d'token: \"' x; curl --token "SECRET" y`,
  String.raw`grep 'curl -u \"a:' f; API_KEY="SECRET" x`,
  String.raw`grep 'curl -u \"a:' f; sshpass -p \"SECRET\" ssh h`,
  'curl -H "Authorization: Token SECRET" https://x',
  "curl -H 'Authorization: ApiKey SECRET' https://x",
  String.raw`bash -c "curl -H \"Authorization: Key SECRET\" https://x"`,
  'curl -H "authorization: GenieKey SECRET" https://x',
  "curl -H 'Proxy-Authorization: Token SECRET' https://x",
  'curl -H "Authorization: Digest SECRET" https://x',
  "{'Authorization': 'Token SECRET', 'Accept': 'text/csv'}",
  "{'Authorization': 'Basic SECRET', 'Accept': 'text/csv'}",
  'headers["Authorization"] = "Token SECRET"',
  'HTTP_AUTHORIZATION="Token SECRET"',
  String.raw`python -c "get(url, headers={\"Authorization\": \"Token SECRET\"})"`,
  "mysql -h db -u root -p'SECRET' reads",
  'mysql "-pSECRET" reads',
  String.raw`ssh h "mysql -p\"SECRET\" reads"`,
  `bash -c 'mysql -p'"'"'SECRET'"'"' reads'`,
  "docker login -u ada -p 'SECRET' quay.io",
  "openssl rsa -passin 'pass:SECRET' -out k",
];
const BARE = [
  String.raw`curl -d "{\"pin_password\": SECRET, \"n\": 1}" https://x`,
  String.raw`curl https://x -H \"A: b; c\" -u ada:SECRET`,
  'GET /x HTTP/1.1\nAuthorization: Token SECRET\nAccept: */*',
  'Authorization: SECRET',
  'Authorization: Api-Key SECRET',
  'Proxy-Authorization: Token SECRET',
  'HTTP_AUTHORIZATION=Token SECRET',
  'curl -H "Cookie: sid=SECRET; lang=SECRET" https://x',
  'Cookie: sid=SECRET',
  "{'Cookie': 'sid=SECRET'}",
  'Authorization: Token "SECRET"',
  'Authorization: Basic "SECRET"',
  'Authorization: Bearer "SECRET"',
  "Authorization: ApiKey 'SECRET'",
  String.raw`Authorization: Token \"SECRET\" x`,
  'Cookie: flag; sid=SECRET',
  'Cookie: a:b=SECRET',
  'Cookie: a="SECRET"; sid=SECRET',
  String.raw`curl -H "Cookie: a=\"SECRET\"; sid=SECRET" https://x`,
  'Cookie: Cookie: sid=SECRET',
  'Set-Cookie: sid=SECRET; Path=/; HttpOnly',
  'mysql -h db -u root -pSECRET reads',
  'mysql -pSECRET<dump.sql',
  "bash -c 'mysqldump -pSECRET reads | gzip > r.gz'",
  'for d in a b; do mysql -pSECRET $d; done',
  'x=$(mysqldump -pSECRET reads)',
  'docker login -u ada -p SECRET quay.io && docker run -p 8080:80 img',
  'podman login \\\n  -u ada \\\n  -p SECRET \\\n  quay.io',
  'sudo docker login -pSECRET',
  'sudo /opt/mysql/mysqldump -pSECRET reads',
  'singularity remote login -u ada -p SECRET',
  'docker run --rm img mysql -pSECRET',
  'docker run --rm mysql openssl rsa -passin pass:SECRET',
  'unzip -P SECRET a.zip',
  '7z x -pSECRET a.7z',
  'redis-cli -a SECRET ping',
  'openssl enc -d -k SECRET',
  'openssl rsa -passin pass:SECRET -out k',
  'lftp -u ada,SECRET sftp://h',
  'smbclient -U ada%SECRET //h/x',
  'sqlcmd -S h -P SECRET',
  'mongosh -p SECRET --quiet',
  'htpasswd -b -C 10 f ada SECRET',
  'htpasswd -nb ada SECRET',
  'synapse login -u ada -p SECRET',
  "Command 'docker login -p SECRET quay.io' returned non-zero exit status 1.",
  'Command failed with exit code 1: mysql -pSECRET reads',
  '+ mysql -pSECRET reads',
  '- run: docker login -p SECRET',
  'os.system("mysql -pSECRET reads")',
  'INFO mysql -pSECRET reads',
  'Running mysql -pSECRET reads',
  '2026-12-01 10:00:00 INFO mysql -pSECRET',
  '2026-12-01T10:00:00.123Z [mysql-1] Executing docker login -p SECRET quay.io',
  '[INFO] mysql -pSECRET',
  'ada@host:~$ mysql -pSECRET reads',
  '[ada@host ~]$ mysql -pSECRET',
  '(base) ada@host:~$ mysql -pSECRET',
  'root@host:/# mysql -pSECRET',
  String.raw`PS C:\> mysql -pSECRET`,
  String.raw`C:\Users\ada> mysql -pSECRET`,
  '  501  mysql -pSECRET',
  'INFO mysql started: docker login -p SECRET quay.io',
  String.raw`Running .\mysql.exe, then: docker login -p SECRET quay.io`,
  String.raw`C:\mysql\bin\mysql.exe -pSECRET reads`,
  String.raw`C:\\mysql\\bin\\mysql.exe -pSECRET reads`,
  String.raw`.\mysql.exe -pSECRET`,
  String.raw`..\bin\mysql -pSECRET`,
  String.raw`tools\mysql.EXE -pSECRET`,
  String.raw`cmd /c "C:\mysql\bin\mysql.exe -pSECRET"`,
  '(mysql -pSECRET)',
  'x=$(echo $(mysql -pSECRET))',
  "(mysql -p'SECRET') > f",
  'bash -c "(mysql -pSECRET)"',
];
// A form whose mask hides more than one word, as it is written and as it reads.
const WHOLE: ReadonlyArray<readonly [string, string]> = [
  ['Authorization: Digest username="ada", response="aaaa1111"',
    'Authorization: Digest ***'],
  [String.raw`curl -H "Authorization: Digest username=\"ada\", response=\"aaaa1111\"" x`,
    'curl -H "Authorization: Digest ***" x'],
  ['Authorization: AWS4-HMAC-SHA256 Credential=A/b, SignedHeaders=host;range, Signature=aaaa1111',
    'Authorization: AWS4-HMAC-SHA256 ***'],
  ["{'Authorization': 'Bearer aaaa1111'}",
    "{'Authorization': '***'}"],
  ['psql postgresql://ada:aaaa1111@bbbb2222@db.example.org/reads',
    'psql postgresql://***@db.example.org/reads'],
  ['postgresql://ada:aaaa1111@h1,postgresql://ada:bbbb2222@h2/reads',
    'postgresql://***@h1,postgresql://***@h2/reads'],
  ['postgresql://ada:aaaa1111@h1;postgresql://ada:bbbb2222@h2/reads',
    'postgresql://***@h1;postgresql://***@h2/reads'],
  ['postgresql://ada:aaaa1111@h1/a?sslmode=require;postgresql://ada:bbbb2222@h2/a?x=1',
    'postgresql://***@h1/a?sslmode=require;postgresql://***@h2/a?x=1'],
  ['postgresql://h1/a?x=1,postgresql://ada:aaaa1111@h2/a',
    'postgresql://h1/a?x=1,postgresql://***@h2/a'],
  [String.raw`bash -c "bash -c \"curl -H \\\"A: b; c\\\" -u ada:aaaa1111 x\""`,
    String.raw`bash -c "bash -c \"curl -H \\\"A: b; c\\\" -u ada:*** x\""`],
  [String.raw`bash -c "tool --password \"it\'s aaaa1111\" x"`,
    String.raw`bash -c "tool --password \"***\" x"`],
  [String.raw`bash -c "curl -u \"ada:it\'s aaaa1111\" x"`,
    String.raw`bash -c "curl -u \"ada:***\" x"`],
  [String.raw`bash -c "sshpass -p \"it\'s aaaa1111\" ssh h"`,
    String.raw`bash -c "sshpass -p \"***\" ssh h"`],
  [String.raw`grep 'sshpass -p \"' f; grep "x\"" g; API_KEY="two aaaa1111"`,
    String.raw`grep 'sshpass -p ***' f; grep "x\"" g; API_KEY="***"`],
  [String.raw`grep "sshpass -p \"a b" f; API_KEY="two aaaa1111" x`,
    'grep "sshpass -p *** b" f; API_KEY="***" x'],
  [String.raw`grep 'sshpass -p \"' f; API_KEY="aaaa1111`,
    `grep 'sshpass -p ***' f; API_KEY="***`],
  [String.raw`bash -c "tool --password \"$(get --token aaaa1111)\""`,
    String.raw`bash -c "tool --password \"***\""`],
  ['mysql -p$PRE"aaaa1111" reads',
    'mysql -p*** reads'],
  ['mysql -p"$PRE"aaaa1111 reads',
    'mysql -p"***" reads'],
  [`bash -c 'mysql -p$PRE"aaaa1111" reads'`,
    "bash -c 'mysql -p*** reads'"],
  ['Authorization: aaaa1111 "GET"',
    'Authorization: *** "GET"'],
  ['Cookie: name=John Smith; sid=aaaa1111',
    'Cookie: name=*** Smith; sid=***'],
  ['Cookie: a=b;; sid=aaaa1111',
    'Cookie: a=***;; sid=***'],
  ['Cookie: a:b=1; sid=aaaa1111',
    'Cookie: a:b=***; sid=***'],
  ['Set-Cookie: sid=aaaa1111; Path=/\nCookie: a=aaaa1111; b=aaaa1111',
    'Set-Cookie: sid=***; Path=/\nCookie: a=***; b=***'],
  [String.raw`bash -c "curl -u \"a:aaaa1111-p\" h"`,
    String.raw`bash -c "curl -u \"a:***\" h"`],
  [String.raw`bash -c "curl -u \"a:my sshpass -p\" h"`,
    String.raw`bash -c "curl -u \"a:***\" h"`],
];
const STAY = [
  String.raw`curl -d "{\"password\": \"$DB_PASS\", \"user\": \"ada\"}" https://x`,
  String.raw`curl -d "{\"password\": $DB_PASS}" https://x`,
  'curl -d "{\\"password\\": ${DB_PASS}, \\"n\\": 1}" https://x',
  'bash -c "tool --password \\"${DB_PASS}\\""',
  String.raw`bash -c "curl -u \"ada:$PW\" https://x"`,
  'curl -H "Authorization: Token $TOKEN" https://x',
  'curl -H "Authorization: Token $(cat token.txt)" https://x',
  'Authorization: Token <token>',
  'headers = {"Authorization": f"Token {token}"}',
  'headers = {"Authorization": "Token " + token}',
  'headers = {"Authorization": "Bearer %s" % token}',
  'curl -H "Cookie: sid=$SID; b=${B}" https://x',
  'mysql -u root -p"$DB_PASS" reads',
  'mysql -p${DB_PASS} reads',
  'mysql -p%DB_PASS% reads',
  'docker login -u ada -p "$(cat token.txt)" quay.io',
  'docker login -p {{ params.pw }}',
  'docker login -p <password>',
  'find /data/mysql -print; cp -p a b; mkdir -p out; samtools view -p x.bam',
  'sudo find /data/mysql -print',
  'nextflow run main.nf -profile docker,test -params-file p.yaml',
  'docker run -p 8080:80 img',
  'docker run -p3306:3306 mysql',
  'mysql -h db -P 3306 -p reads',
  'unzip -p a.zip x | head',
  'docker login --password-stdin',
  'Use docker login -p to sign in',
  'nextflow run main.nf -profile docker',
  'Running mkdir -p out',
  'Running mysql -h db -p reads',
  'INFO unzip -p a.zip x',
  'INFO mysql started',
  'run mysql -p4',
  String.raw`C:\tools\cp.exe -p x`,
  "'[INFO] cp -p x'",
  '(mysql -p$DB)',
  '(mysql -p"$DB" reads)',
  String.raw`bash -c "mysql -p\$DB_PASS"`,
  'mysql -p"$DB_PASS""" reads',
  'Authorization: required',
  'Authorization: 401 Unauthorized',
  'Authorization: Token expired',
  'HTTP 401 Authorization: access denied for user ada',
  'the header "Authorization: Bearer" is missing',
  'the header "Authorization:" is missing in "run 12"',
  "authorization: request.headers.get('x')",
  'Authorization: see https://example.org/auth2',
  'Authorization: Token "expired"',
  'Authorization: Token "$TOKEN"',
  'curl -H "Authorization: Token "$TOKEN"" u',
  'x = "Authorization: Token " "a1b2"',
  'Cookie: a small text the browser keeps',
  'Cookie: a small text; the browser keeps',
  'Cookie: see https://example.org/c?a=b1',
  'name\ttoken\tn\nS1\tATG\t12',
  String.raw`parse error: unexpected token: \"EOF\"`,
  'docker://ubuntu@sha256:d41d8cd98f00b204e9800998ecf8427e',
  'see https://example.org/path@v1 and write to ada@example.org',
  'https://example.org/a,b?x=1,2',
];
const FORMS: ReadonlyArray<readonly [string, string]> = [
  ...[...IN_QUOTES, ...BARE].map(form => [form.split('SECRET').join('aaaa1111'), form.split('SECRET').join('***')] as const),
  ...IN_QUOTES.map(form => [form.replace('SECRET', 'two aaaa1111'), form.replace('SECRET', '***')] as const),
  ...WHOLE,
];

describe('the forms of a credential in a text', () => {
  it.each(FORMS)('%s', (text, masked) => {
    expect(redactSecretText(text)).toBe(masked);
    expect(redactSecretText(masked)).toBe(masked);
  });

  it.each(STAY)('keeps %s', text => {
    expect(redactSecretText(text)).toBe(text);
  });
});

describe('JSON texts inside each other', () => {
  const textsInsideTexts = (count: number, brackets: number, innermost: string) => Array.from({ length: count }).reduce<string>(
    text => `${'['.repeat(brackets)}${JSON.stringify(text)}${']'.repeat(brackets)}`, innermost);
  const read = (value: unknown) => redactInlineSecrets(redactSecrets(value));

  it.each([2, 5, 9, 10, 11, 14])('reads %i of them, the one too deep as a mask', count => {
    for (const name of ['x', 'headers']) {
      for (const brackets of [97, 99]) {
        expect(read({ [name]: textsInsideTexts(count, brackets, 'password=aaaa1111') }))
          .toEqual({ [name]: `${'['.repeat(brackets)}"***"${']'.repeat(brackets)}` });
      }
    }
  });

  it('counts the brackets of all of them', () => {
    const inner = JSON.stringify({ password: 'aaaa1111', n: 1 });
    for (const [count, seen] of [[9, true], [10, false]] as const) {
      const shown = redactSecretText(textsInsideTexts(count, 11, inner));
      expect(shown).not.toContain('aaaa1111');
      expect(shown.includes('n')).toBe(seen);
    }
  });
});

// A text eight times as long may take three times as much more, and a few milliseconds: no limit in seconds.
function expectLinear(textOf: (count: number) => string) {
  const unit = textOf(200).length - textOf(100).length;
  const cost = (size: number) => {
    const text = textOf(Math.ceil((size / unit) * 100));
    return Math.min(...Array.from({ length: 5 }, () => {
      const start = performance.now();
      redactSecretText(text);
      return performance.now() - start;
    }));
  };
  cost(20_000);
  expect(cost(160_000)).toBeLessThanOrEqual(24 * Math.max(cost(20_000), 3));
}

const LAST_NAME = "} {'n': 1, 'value': 1}";
const LAST_LOOSE_NAME = "} { n: 1, value: 1 } [('auth', 1)]";

describe('a text built against the rule', () => {
  const LONG: Record<string, (count: number) => string> = {
    'flags of curl inside each other': n => `curl x; -u a:\\${'\\ -ua:'.repeat(n)}`,
    'quoted users without a colon': n => `curl x${String.raw` -u '\'\''`.repeat(n)}`,
    'users in escaped quotes without a colon': n => `curl x${String.raw` -u \"a`.repeat(n)}`,
    'blanks behind a printed list': n => `["a"${' '.repeat(n)};`,
    'names without a value': n => 'pwd=,'.repeat(n),
    'backslashes behind a name': n => `password${'\\'.repeat(n)}`,
    'values in escaped quotes': n => String.raw`token=\"a`.repeat(n),
    'escaped quotes without their partner': n => `${Array.from({ length: Math.ceil(Math.sqrt(2 * n)) }, (_, i) => `token=${'\\'.repeat(i + 1)}"a`).join(' ')}"`,
    'members in escaped quotes': n => String.raw`token\":a,`.repeat(n),
    'authorization headers': n => 'Authorization: "a '.repeat(n),
    'parameters of a header': n => `Authorization: Digest ${'a="b", '.repeat(n)}`,
    "parts of a header's name": n => `${'a-'.repeat(n)}Authorization`,
    'dots behind a header': n => `Authorization: ${'.'.repeat(n)}A1`,
    'set-cookie headers': n => 'Set-Cookie:'.repeat(n),
    'cookies': n => `Cookie: ${'a=b; '.repeat(n)}`,
    'at signs': n => `https://${'a@'.repeat(n)}`,
    'addresses in a list': n => 'https://a,'.repeat(n),
    'addresses behind a query': n => `https://a?${';https://a'.repeat(n)}`,
    'commands with a password': n => 'mysql -pa; '.repeat(n),
    'NUL in a quoted password': n => `mysql -p'${'\0'.repeat(n)}x1 y' z`,
    'backslashes in a script': n => `bash -c "mysql -p${'\\'.repeat(n)}x y"`,
    'words of one command': n => `mysql ${"'a'".repeat(n)}`,
    'scripts in scripts': n => `bash -c 'mysql "mysql -pa"' `.repeat(n),
    'names without a value below': n => 'password:\n'.repeat(n),
    'names with a blank line below': n => 'password:\n\n'.repeat(n),
    'block headers without a block': n => 'password: |\n'.repeat(n),
    'blocks with a variable': n => 'password: |\n $X\n'.repeat(n),
    'comments behind block headers': n => 'password: |2- #'.repeat(n),
    'marks of a list': n => '- '.repeat(n),
    'users with a password': n => 'user: a\npass: b\n'.repeat(n),
    'deeper lines below a user': n => 'user: a\n  x\n'.repeat(n),
    'comments below a user': n => 'user: a\n# c\n'.repeat(n),
    'quoted names without a value': n => "'pass': ".repeat(n),
    'quoted names in escaped quotes': n => String.raw`\'pass\': '`.repeat(n),
    'members of a form without a value': n => 'pass='.repeat(n),
    'members of a form with a comma': n => 'pass=,'.repeat(n),
    'members of a form': n => '&pass='.repeat(n),
    'cookies without a pair': n => 'Cookie: a;'.repeat(n),
    'cookie headers': n => 'Cookie: '.repeat(n),
    'set-cookie headers with a name': n => 'Set-Cookie:a'.repeat(n),
    'log words with a bracket': n => `${'INFO ['.repeat(n)}mysql -pa`,
    'times in front of a command': n => `${'1 '.repeat(n)}mysql -pa`,
    'a long word with backslashes': n => `mysql ${String.raw`\a`.repeat(n)}`,
    'commands in brackets': n => '(mysql -pX1)'.repeat(n),
    'brackets behind a command': n => `(mysql -pa${')'.repeat(n)}`,
    'parts of a password': n => `mysql -p${'$A"x"'.repeat(n)}`,
    'curl quotes that end at sshpass': n => `curl x${String.raw` -u \"a: sshpass -p`.repeat(n)}`,
    'words of sshpass in quotes of curl': n => `curl -u \\"a:${'sshpass '.repeat(n)}\\"x`,
    'objects that name a member twice': n => `[${Array.from({ length: n }, () => '{"a": 1, "a": 2}').join(', ')}]`,
    'objects that never close': n => '{"a":'.repeat(n),
    'lists that never close': n => '['.repeat(n),
    'brackets in quotes in lists that never close': n => '["{",'.repeat(n),
    'brackets in quotes that pair up in two ways': n => `{${'"{":"{",'.repeat(n)}`,
    'objects of a name and its value': n => `INFO ${'{"name":"API_KEY","value":"aaaa1111"} '.repeat(n)}`,
    'a cut-off object with many members': n => `INFO {${'"a":1,'.repeat(n)}`,
    'a cut-off text in an object': n => `{"a":"${'b'.repeat(n)}`,
    // The reader of dictionaries and the like stops behind the last secret name, so each of these has one at its end.
    'dictionaries': n => "{'name': 'API_KEY', 'value': 'aaaa1111'} ".repeat(n),
    'dictionaries that never close': n => `${"{'a':".repeat(n)}${LAST_NAME}`,
    'brackets in quotes of two kinds': n => `{${`'{':'{"',`.repeat(n)}${LAST_NAME}`,
    'brackets in quotes of three kinds': n => `${String.raw`{'{"{\"`.repeat(n)}${LAST_NAME}`,
    'quotes in angle brackets': n => `{${`"{'a':'":<',>,`.repeat(n)}${LAST_NAME}`,
    'objects that Python shortens': n => (
      `jobs=[${Array.from({ length: n }, (_, i) => `<Job {'id': ${i}, 'state': 'ok', ...>`).join(', ')}${LAST_NAME}`),
    'objects cut off in angle brackets': n => `{'a':1${",<{'a':1,>".repeat(n)}${LAST_NAME}`,
    'objects cut off in angle brackets in front of a call': n => `{'a':1${",<{'a':1,>()".repeat(n)}${LAST_NAME}`,
    'backslashes in a dictionary': n => `{'a':'${'\\'.repeat(n)}${LAST_NAME}`,
    'objects in escaped quotes that never close': n => `${String.raw`{\"a\":`.repeat(n)}${LAST_NAME}`,
    'numbers under the name of a password': n => `{"password":[${'1,'.repeat(n)}"x"]`,
    'objects of Node': n => "{ name: 'API_KEY', value: 'aaaa1111' } ".repeat(n),
    'objects of Node that never close': n => `${'{ a: '.repeat(n)}${LAST_LOOSE_NAME}`,
    'objects of Java that never close': n => `${'{a=b,(a=b,[a='.repeat(n)}${LAST_LOOSE_NAME}`,
    'a value of Java with many commas': n => `{a=${'b,'.repeat(n)}${LAST_LOOSE_NAME}`,
    'a value of Java with many blanks': n => `{a=b${' '.repeat(n)}${LAST_LOOSE_NAME}`,
    'a text of Node in many pieces': n => `{ a: ${"'b' + ".repeat(n)}${LAST_LOOSE_NAME}`,
    'tuples that never close': n => `${"[('a',".repeat(n)}${LAST_LOOSE_NAME}`,
    'brackets in quotes of three kinds without a name in quotes': n => (
      `{a:${`'f(a=,{"<>(a={:\`>>([('a',`.repeat(n)}${LAST_LOOSE_NAME}`),
  };

  it.each(Object.entries(LONG))('takes no longer for %s than its length asks', (_name, textOf) => {
    expectLinear(textOf);
  });

  it('takes no longer for blocks one blank deeper each than its length asks', () => {
    // The length grows with the square of the number of lines.
    const blocks = (lines: number) => Array.from({ length: lines }, (_, i) => `${' '.repeat(i)}password: |`).join('\n');
    expectLinear(n => blocks(Math.round(Math.sqrt(2 * n))));
  });
});

it('changes no string of the shipped templates', () => {
  const folder = resolve(process.cwd(), '../templates');
  const strings = (value: unknown): string[] => (typeof value === 'string' ? [value]
    : value && typeof value === 'object' ? Object.entries(value).flatMap(([key, item]) => [key, ...strings(item)]) : []);
  const texts = new Set(readdirSync(folder).filter(name => name.endsWith('.json'))
    .flatMap(name => strings(JSON.parse(readFileSync(resolve(folder, name), 'utf8')))));
  expect(texts.size).toBeGreaterThan(1_000);
  expect([...texts].filter(text => redactSecretText(text) !== text)).toEqual([]);
});
