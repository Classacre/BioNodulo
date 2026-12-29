import { describe, expect, it } from 'vitest';
import { redactSecrets } from '../utils/redaction';
import { readEveryMember, redactInlineSecrets, redactSecretText } from '../utils/secretText';

// Credentials that the text rule finds by lines: a YAML block, a value below its name, "pass" beside a user, and a JSON
// text that names a member twice, with the texts beside them that must stay as they are. The backend and the
// website run the same texts against their copies (tests/contract/test_text_rule_lines.py,
// __tests__/mcp-text-rule-lines.test.ts there).

// SECRET stands for the credential, and for the mask where the text is read.
const LINES = [
  'password: |\n  SECRET\nuser: ada',
  'password: >-\n  SECRET\nuser: ada',
  '- password: |\n    SECRET\n  user: ada',
  '- - token: |\n      SECRET\n    user: ada',
  'pass: |\n  SECRET',
  'pwd: >\n  SECRET',
  '"password": |2-  # c\n  SECRET\nuser: ada',
  'DB_PASSWORD: |+\n\n    SECRET\n\nuser: ada',
  'password: |\r\n  SECRET\r\nuser: ada\r\n',
  'api_key:\n  SECRET\nuser: ada',
  'password:\n  "SECRET"\nuser: ada',
  "- password:  # of the reader\n\n    'SECRET'  # old\n\n  user: ada",
  'password:\r\n  SECRET;\r\nuser: ada',
  '"password":\n  "SECRET",',
  '{\n  "user": "ada",\n  "password":\n    "SECRET",\n  "n": 1',
  'pass:\n  SECRET',
  'token:\n  SECRET',
  'user: bob\npass: SECRET',
  'login: bob\npwd: SECRET',
  'USER=bob\nPASS=SECRET',
  'user: bob\nhost: h\npass: SECRET',
  'pass = SECRET;\nuser_name = bob;',
  `pass: "SECRET",\nusername: 'bob',`,
  'export USER=bob\nexport PASS=SECRET',
  'set USER=bob\r\nset PASS=SECRET\r\n',
  'user: ada\nroles:\n  - a\npass: SECRET  # old',
  'user: ada\n# note\n  # another\npass: SECRET',
  'n: 1\ndb:\n  user: ada\n  pass: SECRET\nm: 2',
  'db:\n  user: ada\n  pool:\n    pass: 12\n  pass: SECRET',
  '- user: ada\n  pass: SECRET\n- user: bob\n  pass: SECRET',
  "{'user': 'ada', 'pass': 'SECRET'}",
  "{'pwd': 'SECRET'}",
  "{'user': 'ada', 'pass': 'SECRET",
  `curl -d '{"user": "ada", "pass": "SECRET"}' https://x`,
  String.raw`curl -d "{\"pass\": \"SECRET\", \"user\": \"ada\"}" https://x`,
  `$login['pass'] = "SECRET";`,
  "array('user' => 'ada', 'pass' => 'SECRET')",
  "curl -d 'user=a&pass=SECRET' https://x",
  "curl -d 'pass=SECRET&user=a' https://x",
  'pwd=SECRET&user=a',
  'user=a&pass=SECRET',
  // The value in the name's own column, which no indentation sets apart.
  'password:\nSECRET\nuser: ada',
  'api_key:\nSECRET',
  '- password:\n  SECRET\n  user: ada',
];
// A text whose mask hides more than one word, as it is written and as it reads.
const WHOLE: ReadonlyArray<readonly [string, string]> = [
  ['password: |\n  aaaa1111\n  bbbb2222\nuser: ada',
    'password: |\n  ***\nuser: ada'],
  ['password: >\n\n  aaaa1111\n\n    bbbb2222\n\n\nuser: ada',
    'password: >\n\n  ***\n\n\nuser: ada'],
  ['password: |\n  $DB_PASS\n  aaaa1111',
    'password: |\n  ***'],
  ['private_key: |\n  -----BEGIN PRIVATE KEY-----\n  aaaa1111\n  -----END PRIVATE KEY-----\nuser: ada',
    'private_key: |\n  ***\nuser: ada'],
  ['user: ada\npass: aaaa1111\n\nuser: bob\npass: 12\npwd: aaaa1111',
    'user: ada\npass: ***\n\nuser: bob\npass: 12\npwd: ***'],
  // Without a blank behind the colon nothing tells the next setting from a password with a colon in it (hunter2:extra),
  // so the line is hidden.
  ['password:\nother:x', 'password:\n***'],
];
const STAY = [
  'secret:\n  secretName: team',
  'def f(token):\n    """Read.\n\n    token:\n        The token to use.\n    """',
  'token:\n    str',
  'Unexpected token:\n    process x {',
  'tokens:\n  x',
  'password:\n  user: ada\n  x: 1',
  'password:\n\nuser: ada',
  'password:\n- a',
  'password:\n  required:',
  'password:\n  false\nuser: ada',
  'password: |\n  $DB_PASS',
  'password:\n  {{ pw }}',
  'password:\n  ${DB_PASS}\nuser: ada',
  'password:\n  <password>',
  'user: ada\npass: $DB_PASS',
  'export USER=ada\nexport PASS=${DB_PASS}',
  'user=a&pass=$PW',
  "{'user': 'ada', 'pass': '%s'}",
  'pass: 12',
  'tests pass: 12',
  'pass: x',
  'PASS=x',
  'user: ada\npass: 12\nfail: 3',
  'user: ada\npass: yes',
  'user: ada\npass: OK',
  'user: ada\npass: all tests passed',
  'user: ada\npwd: /home/ada',
  'user: ada\npwd: C:\\Users\\ada',
  'pass: |\n  98.5%',
  'pwd:\n  ../data',
  'reads: 1200\npass: 1188\nfail: 12',
  "{'pass': 1200, 'fail': 3}",
  "{'pass': '1200', 'fail': '3'}",
  "{'pwd': '/data'}",
  'pass=12&fail=3',
  'bypass=1&x=2',
  'low/pass=5a&x=2',
  'pass=x y&z',
  'export USER=ada\nexport PASS=12',
  'user: ada\nroles:\n  - a\npass: 12',
  'user: ada\n\npass: x',
  'user: ada\nIt works.\npass: x',
  '- user: ada\n- pass: x',
  'db:\n  user: ada\npass: x',
  'user:\npass: x',
  '#CHROM\tPOS\tFILTER\nchr1\t12\tPASS\nchr1\t15\tPASS',
  'gene\ttoken\tcount\nTP53\tATG\t12',
  '{"filter": "a", "filter": "b"}',
  // In the name's own column: an ordinary name above a number, and the next setting of its own, which is no
  // value of the name above it.
  'port:\n8080',
  'password:\nother: x',
  'password:\nOTHER=x',
];
// A JSON text that names a member twice reads *** as a whole when any of its members holds a credential.
const TWICE = [
  '{"password": "aaaa1111", "password": ""}',
  '{"password": "", "user": "ada", "password": "aaaa1111"}',
  '{"dsn": "aaaa1111", "dsn": ""}',
  '[1, {"a": {"dsn": {"x": "aaaa1111"}, "dsn": 1}}]',
  '{"note": "tool --token aaaa1111", "note": "x"}',
  '{"command": ["mysql",\n  "-paaaa1111"], "command": []}',
  String.raw`{"body": "{\"dsn\": \"aaaa1111\"}", "body": ""}`,
  '{"name": "API_KEY", "value": "aaaa1111", "value": ""}',
  '{"value": "aaaa1111", "value": "", "key": "API_KEY"}',
  '{"name": "API_KEY", "value": "aaaa1111", "name": "x"}',
  '{"headers": "X-Api-Key: aaaa1111", "headers": ""}',
  String.raw`{"p\u0061ssword": "aaaa1111", "password": ""}`,
  String.raw`{"a\"b": 1, "a\"b": {"dsn": "aaaa1111"}}`,
];
const TWICE_STAY = [
  '{"filter": "a", "filter": "b"}',
  '{"password": "", "password": ""}',
  '{"filter": "a:b", "filter": {"filter": "c", "n": ["filter:", {"filter": 1}]}}',
  '[{"filter": "a"}, {"filter": "b"}]',
  String.raw`{"a": 1, "a": "\"b\": 2", "b": null}`,
];
const FORMS: ReadonlyArray<readonly [string, string]> = [
  ...LINES.map(form => [form.split('SECRET').join('aaaa1111'), form.split('SECRET').join('***')] as const),
  // In quotes the credential may be two words.
  ...LINES.filter(form => /["']SECRET/.test(form))
    .map(form => [form.split('SECRET').join('two aaaa1111'), form.split('SECRET').join('***')] as const),
  ...WHOLE,
];

describe('a credential that the lines around it tell', () => {
  it.each(FORMS)('%j', (text, masked) => {
    expect(redactSecretText(text)).toBe(masked);
    expect(redactSecretText(masked)).toBe(masked);
  });

  it.each(STAY)('keeps %j', text => {
    expect(redactSecretText(text)).toBe(text);
  });
});

describe('a JSON text that names a member twice', () => {
  it.each(TWICE)('hides %s as a whole', text => {
    expect(redactSecretText(text)).toBe('***');
  });

  it.each(TWICE_STAY)('keeps %s', text => {
    expect(redactSecretText(text)).toBe(text);
  });

  it('hides one that is a member on its own', () => {
    const inner = '{"dsn": "aaaa1111", "dsn": ""}';
    expect(redactSecretText(JSON.stringify({ body: inner, n: 1 }))).toBe('{"body":"***","n":1}');
  });

  it('is hidden as headers, whatever the name rule leaves of it', () => {
    for (const last of ['', 'Bearer x']) {
      const headers = `{"Authorization": "Token aaaa1111", "Authorization": "${last}"}`;
      expect(JSON.stringify(redactInlineSecrets(redactSecrets({ headers })))).not.toContain('aaaa1111');
    }
    const plain = { headers: '{"Accept": "text/csv", "Accept": "text/plain"}' };
    expect(redactInlineSecrets(redactSecrets(plain))).toEqual(plain);
  });

  it('is read with every member and the name that makes it a pair', () => {
    expect(readEveryMember('{"a": 1, "b": [{"a": 2}]}')).toBeUndefined();
    expect(readEveryMember('{"a": 1, "a": {"b": 2}}')).toEqual([{ a: 1 }, { a: { b: 2 } }]);
    expect(readEveryMember('{"value": "x", "name": "dbPassword", "value": "y"}'))
      .toEqual([{ name: 'dbPassword', value: 'x' }, { name: 'dbPassword' }, { name: 'dbPassword', value: 'y' }]);
  });
});
