"""The ways to write a credential in a command, a header, a request body or a URL that the text rule knows.

Each form is checked in the backend and in the MCP package's copy, with the texts beside it that must stay as they are:
a variable in the credential's place, the same flag of another program, an ordinary sentence. The editor and the website
run the same forms against their copies (web/src/test/secretTextForms.test.ts, __tests__/mcp-text-rule-forms.test.ts).
"""

from __future__ import annotations

import json
from collections.abc import Callable, Iterator
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

from bionodulo.core.credentials import (
    REDACTED,
    UnknownMaskError,
    masked_pieces,
    read_view,
    redact_error_text,
    redact_shell_text,
    redact_value_text,
    restore_masked,
    same_value,
)
from bionodulo.execution.engine.dry_run import redact_command
from tests.contract.test_inline_secret_text import mcp_masking  # noqa: F401

_ROOT = Path(__file__).resolve().parents[2]
WORD = "aaaa1111"
WORDS = f"two {WORD}"

# SECRET stands for the credential, and for the mask where the text is read.
IN_QUOTES = (
    # In escaped quotes, also two scripts deep.
    r'curl -d "{\"password\": \"SECRET\", \"user\": \"ada\"}" https://x',
    r'ssh h "curl -d \"{\\\"api_key\\\": \\\"SECRET\\\", \\\"n\\\": 1}\" https://x"',
    r'bash -c "tool --password \"SECRET\" --threads 4"',
    r'bash -c "DB_PASSWORD=\"SECRET\" tool"',
    r'bash -c "PWD=\"SECRET\" tool"',
    r"tool $'--token \'SECRET\' x'",
    r'bash -c "curl -u \"ada:SECRET\" https://x"',
    r'bash -c "curl --user=\"ada:SECRET\" https://x"',
    r'bash -c "sshpass -p \"SECRET\" ssh h"',
    r"tool --password \"SECRET",
    # An escaped quote without its partner takes nothing from what follows.
    r"""grep 'password=\"' conf; API_KEY="SECRET" tool""",
    "re.search('password: \\\"(.*)', s); api_key=\"SECRET\"",
    r"""awk -F'password=\"' '{print $2}' conf; API_KEY="SECRET" tool""",
    r"""cut -d'token: \"' x; curl --token "SECRET" y""",
    r"""grep 'curl -u \"a:' f; API_KEY="SECRET" x""",
    r"""grep 'curl -u \"a:' f; sshpass -p \"SECRET\" ssh h""",
    # An authorization header with any scheme, or none.
    'curl -H "Authorization: Token SECRET" https://x',
    "curl -H 'Authorization: ApiKey SECRET' https://x",
    r'bash -c "curl -H \"Authorization: Key SECRET\" https://x"',
    'curl -H "authorization: GenieKey SECRET" https://x',
    "curl -H 'Proxy-Authorization: Token SECRET' https://x",
    'curl -H "Authorization: Digest SECRET" https://x',
    "{'Authorization': 'Token SECRET', 'Accept': 'text/csv'}",
    "{'Authorization': 'Basic SECRET', 'Accept': 'text/csv'}",
    'headers["Authorization"] = "Token SECRET"',
    'HTTP_AUTHORIZATION="Token SECRET"',
    r'python -c "get(url, headers={\"Authorization\": \"Token SECRET\"})"',
    # The password on a program's own flag.
    "mysql -h db -u root -p'SECRET' reads",
    'mysql "-pSECRET" reads',
    r'ssh h "mysql -p\"SECRET\" reads"',
    "bash -c 'mysql -p'\"'\"'SECRET'\"'\"' reads'",
    "docker login -u ada -p 'SECRET' quay.io",
    "openssl rsa -passin 'pass:SECRET' -out k",
)
BARE = (
    r'curl -d "{\"pin_password\": SECRET, \"n\": 1}" https://x',
    r'curl https://x -H \"A: b; c\" -u ada:SECRET',
    "GET /x HTTP/1.1\nAuthorization: Token SECRET\nAccept: */*",
    "Authorization: SECRET",
    "Authorization: Api-Key SECRET",
    "Proxy-Authorization: Token SECRET",
    "HTTP_AUTHORIZATION=Token SECRET",
    'curl -H "Cookie: sid=SECRET; lang=SECRET" https://x',
    "Cookie: sid=SECRET",
    "{'Cookie': 'sid=SECRET'}",
    # An authorization header with its credential in quotes of its own.
    'Authorization: Token "SECRET"',
    'Authorization: Basic "SECRET"',
    'Authorization: Bearer "SECRET"',
    "Authorization: ApiKey 'SECRET'",
    r"Authorization: Token \"SECRET\" x",
    # A cookie behind an entry that is none, with a colon in its name, or in quotes.
    "Cookie: flag; sid=SECRET",
    "Cookie: a:b=SECRET",
    'Cookie: a="SECRET"; sid=SECRET',
    r'curl -H "Cookie: a=\"SECRET\"; sid=SECRET" https://x',
    "Cookie: Cookie: sid=SECRET",
    "Set-Cookie: sid=SECRET; Path=/; HttpOnly",
    "mysql -h db -u root -pSECRET reads",
    "mysql -pSECRET<dump.sql",
    "bash -c 'mysqldump -pSECRET reads | gzip > r.gz'",
    "for d in a b; do mysql -pSECRET $d; done",
    "x=$(mysqldump -pSECRET reads)",
    "docker login -u ada -p SECRET quay.io && docker run -p 8080:80 img",
    "podman login \\\n  -u ada \\\n  -p SECRET \\\n  quay.io",
    "sudo docker login -pSECRET",
    "sudo /opt/mysql/mysqldump -pSECRET reads",
    "singularity remote login -u ada -p SECRET",
    "docker run --rm img mysql -pSECRET",
    "docker run --rm mysql openssl rsa -passin pass:SECRET",
    "unzip -P SECRET a.zip",
    "7z x -pSECRET a.7z",
    "redis-cli -a SECRET ping",
    "openssl enc -d -k SECRET",
    "openssl rsa -passin pass:SECRET -out k",
    "lftp -u ada,SECRET sftp://h",
    "smbclient -U ada%SECRET //h/x",
    "sqlcmd -S h -P SECRET",
    "mongosh -p SECRET --quiet",
    "htpasswd -b -C 10 f ada SECRET",
    "htpasswd -nb ada SECRET",
    "synapse login -u ada -p SECRET",
    # Where a command stands in other text.
    "Command 'docker login -p SECRET quay.io' returned non-zero exit status 1.",
    "Command failed with exit code 1: mysql -pSECRET reads",
    "+ mysql -pSECRET reads",
    "- run: docker login -p SECRET",
    'os.system("mysql -pSECRET reads")',
    # Behind a log word, a time, a prompt or a history number.
    "INFO mysql -pSECRET reads",
    "Running mysql -pSECRET reads",
    "2026-12-01 10:00:00 INFO mysql -pSECRET",
    "2026-12-01T10:00:00.123Z [mysql-1] Executing docker login -p SECRET quay.io",
    "[INFO] mysql -pSECRET",
    "ada@host:~$ mysql -pSECRET reads",
    "[ada@host ~]$ mysql -pSECRET",
    "(base) ada@host:~$ mysql -pSECRET",
    "root@host:/# mysql -pSECRET",
    "PS C:\\> mysql -pSECRET",
    "C:\\Users\\ada> mysql -pSECRET",
    "  501  mysql -pSECRET",
    "INFO mysql started: docker login -p SECRET quay.io",
    "Running .\\mysql.exe, then: docker login -p SECRET quay.io",
    # A program by its Windows path.
    "C:\\mysql\\bin\\mysql.exe -pSECRET reads",
    "C:\\\\mysql\\\\bin\\\\mysql.exe -pSECRET reads",
    ".\\mysql.exe -pSECRET",
    "..\\bin\\mysql -pSECRET",
    "tools\\mysql.EXE -pSECRET",
    'cmd /c "C:\\mysql\\bin\\mysql.exe -pSECRET"',
    # The brackets around a command stay.
    "(mysql -pSECRET)",
    "x=$(echo $(mysql -pSECRET))",
    "(mysql -p'SECRET') > f",
    'bash -c "(mysql -pSECRET)"',
)
FORMS = [
    *((form, secret) for form in IN_QUOTES for secret in (WORD, WORDS)),
    *((form, WORD) for form in BARE),
]
# A form whose mask hides more than one word, as it is written and as it reads.
WHOLE = {
    f'Authorization: Digest username="ada", response="{WORD}"': "Authorization: Digest ***",
    f'curl -H "Authorization: Digest username=\\"ada\\", response=\\"{WORD}\\"" x': 'curl -H "Authorization: Digest ***" x',
    f"Authorization: AWS4-HMAC-SHA256 Credential=A/b, SignedHeaders=host;range, Signature={WORD}":
        "Authorization: AWS4-HMAC-SHA256 ***",
    f"{{'Authorization': 'Bearer {WORD}'}}": "{'Authorization': '***'}",
    f"psql postgresql://ada:{WORD}@bbbb2222@db.example.org/reads": "psql postgresql://***@db.example.org/reads",
    f"postgresql://ada:{WORD}@h1,postgresql://ada:bbbb2222@h2/reads": "postgresql://***@h1,postgresql://***@h2/reads",
    f"postgresql://ada:{WORD}@h1;postgresql://ada:bbbb2222@h2/reads":
        "postgresql://***@h1;postgresql://***@h2/reads",
    f"postgresql://ada:{WORD}@h1/a?sslmode=require;postgresql://ada:bbbb2222@h2/a?x=1":
        "postgresql://***@h1/a?sslmode=require;postgresql://***@h2/a?x=1",
    f"postgresql://h1/a?x=1,postgresql://ada:{WORD}@h2/a":
        "postgresql://h1/a?x=1,postgresql://***@h2/a",
    'bash -c "bash -c \\"curl -H \\\\\\"A: b; c\\\\\\" -u ada:aaaa1111 x\\""':
        'bash -c "bash -c \\"curl -H \\\\\\"A: b; c\\\\\\" -u ada:*** x\\""',
    # The other kind of quote, escaped, is part of the value.
    f'bash -c "tool --password \\"it\\\'s {WORD}\\" x"': 'bash -c "tool --password \\"***\\" x"',
    f'bash -c "curl -u \\"ada:it\\\'s {WORD}\\" x"': 'bash -c "curl -u \\"ada:***\\" x"',
    f'bash -c "sshpass -p \\"it\\\'s {WORD}\\" ssh h"': 'bash -c "sshpass -p \\"***\\" ssh h"',
    # Behind an escaped quote without its partner the password is one word, and what follows is read on its own.
    f"grep 'sshpass -p \\\"' f; grep \"x\\\"\" g; API_KEY=\"{WORDS}\"":
        "grep 'sshpass -p ***' f; grep \"x\\\"\" g; API_KEY=\"***\"",
    f'grep "sshpass -p \\"a b" f; API_KEY="{WORDS}" x': 'grep "sshpass -p *** b" f; API_KEY="***" x',
    # A text cut off behind an escaped quote without its partner.
    f"grep 'sshpass -p \\\"' f; API_KEY=\"{WORD}": "grep 'sshpass -p ***' f; API_KEY=\"***",
    f'bash -c "tool --password \\"$(get --token {WORD})\\""': 'bash -c "tool --password \\"***\\""',
    # A variable with more of the password beside it.
    f'mysql -p$PRE"{WORD}" reads': "mysql -p*** reads",
    f'mysql -p"$PRE"{WORD} reads': 'mysql -p"***" reads',
    f"bash -c 'mysql -p$PRE\"{WORD}\" reads'": "bash -c 'mysql -p*** reads'",
    # The quoted word behind a credential is left as it stands.
    f'Authorization: {WORD} "GET"': 'Authorization: *** "GET"',
    f"Cookie: name=John Smith; sid={WORD}": "Cookie: name=*** Smith; sid=***",
    f"Cookie: a=b;; sid={WORD}": "Cookie: a=***;; sid=***",
    f"Cookie: a:b=1; sid={WORD}": "Cookie: a:b=***; sid=***",
    f"Set-Cookie: sid={WORD}; Path=/\nCookie: a={WORD}; b={WORD}": "Set-Cookie: sid=***; Path=/\nCookie: a=***; b=***",
    # A password that ends as sshpass's flag does.
    f'bash -c "curl -u \\"a:{WORD}-p\\" h"': 'bash -c "curl -u \\"a:***\\" h"',
    'bash -c "curl -u \\"a:my sshpass -p\\" h"': 'bash -c "curl -u \\"a:***\\" h"',
}
STAY = (
    # A variable or a placeholder where the credential would be.
    r'curl -d "{\"password\": \"$DB_PASS\", \"user\": \"ada\"}" https://x',
    r'curl -d "{\"password\": $DB_PASS}" https://x',
    r'curl -d "{\"password\": ${DB_PASS}, \"n\": 1}" https://x',
    r'bash -c "tool --password \"${DB_PASS}\""',
    r'bash -c "curl -u \"ada:$PW\" https://x"',
    'curl -H "Authorization: Token $TOKEN" https://x',
    'curl -H "Authorization: Token $(cat token.txt)" https://x',
    "Authorization: Token <token>",
    'headers = {"Authorization": f"Token {token}"}',
    'headers = {"Authorization": "Token " + token}',
    'headers = {"Authorization": "Bearer %s" % token}',
    'curl -H "Cookie: sid=$SID; b=${B}" https://x',
    'mysql -u root -p"$DB_PASS" reads',
    "mysql -p${DB_PASS} reads",
    "mysql -p%DB_PASS% reads",
    'docker login -u ada -p "$(cat token.txt)" quay.io',
    "docker login -p {{ params.pw }}",
    "docker login -p <password>",
    # The same flag of another program, or of none.
    "find /data/mysql -print; cp -p a b; mkdir -p out; samtools view -p x.bam",
    "sudo find /data/mysql -print",
    "nextflow run main.nf -profile docker,test -params-file p.yaml",
    "docker run -p 8080:80 img",
    "docker run -p3306:3306 mysql",
    "mysql -h db -P 3306 -p reads",
    "unzip -p a.zip x | head",
    "ssh mysql -p22",
    "docker login --password-stdin",
    "Use docker login -p to sign in",
    "nextflow run main.nf -profile docker",
    "Running mkdir -p out",
    "Running mysql -h db -p reads",
    "INFO unzip -p a.zip x",
    "INFO mysql started",
    "run mysql -p4",
    "C:\\tools\\cp.exe -p x",
    "'[INFO] cp -p x'",
    "(mysql -p$DB)",
    '(mysql -p"$DB" reads)',
    'bash -c "mysql -p\\$DB_PASS"',
    'mysql -p"$DB_PASS""" reads',
    "mongosh -p --quiet",
    # A sentence, a status, code.
    "Authorization: required",
    "Authorization: 401 Unauthorized",
    "Authorization: Token expired",
    "HTTP 401 Authorization: access denied for user ada",
    'the header "Authorization: Bearer" is missing',
    'the header "Authorization:" is missing in "run 12"',
    "authorization: request.headers.get('x')",
    "Authorization: see https://example.org/auth2",
    'Authorization: Token "expired"',
    'Authorization: Token "$TOKEN"',
    'curl -H "Authorization: Token "$TOKEN"" u',
    'x = "Authorization: Token " "a1b2"',
    "Cookie: a small text the browser keeps",
    "Cookie: a small text; the browser keeps",
    "Cookie: see https://example.org/c?a=b1",
    "name\ttoken\tn\nS1\tATG\t12",
    r'parse error: unexpected token: \"EOF\"',
    # An "@" that ends no user info, and a list of hosts.
    "docker://ubuntu@sha256:d41d8cd98f00b204e9800998ecf8427e",
    "see https://example.org/path@v1 and write to ada@example.org",
    "https://example.org/a,b?x=1,2",
)


@pytest.fixture(params=["value", "error", "mcp"])
def read(request: pytest.FixtureRequest) -> Callable[[str], str]:
    """The rule as the assistant, a run's error and a host of the MCP package read a text."""
    if request.param == "mcp":
        masking: ModuleType = request.getfixturevalue("mcp_masking")
        return masking.mask_definition
    return redact_value_text if request.param == "value" else redact_error_text


@pytest.mark.parametrize(("form", "secret"), FORMS)
def test_a_form_loses_its_credential_and_nothing_else(form: str, secret: str, read: Callable[[str], str]) -> None:
    shown = read(form.replace("SECRET", secret))
    assert shown == form.replace("SECRET", REDACTED)
    assert read(shown) == shown


@pytest.mark.parametrize(("text", "masked"), WHOLE.items())
def test_a_form_of_several_words_is_masked_as_a_whole(text: str, masked: str, read: Callable[[str], str]) -> None:
    assert read(text) == masked
    assert read(masked) == masked


@pytest.mark.parametrize("text", STAY)
def test_what_only_looks_like_a_form_stays(text: str, read: Callable[[str], str]) -> None:
    assert read(text) == text


def test_no_string_of_the_templates_and_the_catalogue_changes() -> None:
    def strings(value: Any) -> Iterator[str]:
        if isinstance(value, str):
            yield value
        elif isinstance(value, (dict, list)):
            for item in value:
                yield from strings(item)
                if isinstance(value, dict):
                    yield from strings(value[item])

    nodes = _ROOT / "bionodulo" / "nodes"
    files = [*(_ROOT / "templates").glob("*.json"), nodes / "node_metadata.json", nodes / "node_index.json"]
    texts = {text for path in files for text in strings(json.loads(path.read_text(encoding="utf-8")))}
    assert len(texts) > 10_000
    assert [text for text in texts if redact_value_text(text) != text] == []


# The plan of a dry run


@pytest.mark.parametrize("name", ["sig", "Signature", "X-Amz-Signature"])
def test_a_dry_run_hides_the_signature_of_a_url_and_keeps_the_rest_of_it(name: str) -> None:
    url = f"https://ada@h.org/x.bam?db=1&{name}={WORD}&part=2"
    shown = f"https://***@h.org/x.bam?db=1&{name}=***&part=2"
    assert redact_shell_text(f"wget '{url}'") == f"wget '{shown}'"
    assert redact_command(f"wget '{url}'", {}) == f"wget '{shown}'"
    assert redact_command(["wget", url, "-O", "x.bam"], {}) == ["wget", shown, "-O", "x.bam"]
    assert redact_shell_text(f"wget 'https://h/x?{name}=$SIG&a=1'") == f"wget 'https://h/x?{name}=$SIG&a=1'"


def test_a_dry_run_keeps_the_user_name_of_a_url_in_a_command_string_only() -> None:
    assert redact_command(f"psql postgresql://ada:{WORD}@h/x?db=1", {}) == "psql postgresql://ada:***@h/x?db=1"
    assert redact_command(["psql", f"postgresql://ada:{WORD}@h/x?db=1"], {}) == ["psql", "postgresql://***@h/x?db=1"]


def test_a_dry_run_reads_the_script_among_the_arguments() -> None:
    assert redact_command(["bash", "-c", f"mysql -p{WORD} reads"], {}) == ["bash", "-c", "mysql -p*** reads"]


# JSON texts inside each other


def _texts_inside_texts(count: int, brackets: int, innermost: str) -> str:
    text = innermost
    for _ in range(count):
        text = "[" * brackets + json.dumps(text) + "]" * brackets
    return text


@pytest.mark.parametrize("name", ["x", "headers"])
@pytest.mark.parametrize("count", [2, 5, 9, 10, 11, 14])
@pytest.mark.parametrize("brackets", [97, 99])
def test_a_json_text_too_deep_inside_others_reads_as_a_whole_mask(name: str, count: int, brackets: int) -> None:
    text = _texts_inside_texts(count, brackets, f"password={WORD}")
    assert read_view({name: text}, "") == {name: "[" * brackets + f'"{REDACTED}"' + "]" * brackets}


def test_the_levels_of_json_texts_inside_each_other_add_up() -> None:
    inner = json.dumps({"password": WORD, "n": 1})
    assert json.loads(redact_value_text(_texts_inside_texts(9, 11, inner)))  # 99 brackets and one of the innermost text
    for count, seen in ((9, True), (10, False)):
        shown = redact_value_text(_texts_inside_texts(count, 11, inner))
        assert WORD not in shown and ('n' in shown) is seen


@pytest.mark.parametrize("name", ["x", "headers"])
def test_an_edit_beside_a_json_text_too_deep_is_refused(name: str, mcp_masking: ModuleType) -> None:  # noqa: F811
    # Read on its own the text inside would show its brackets; inside the object it is one level too deep.
    stored = {name: json.dumps({"a": _texts_inside_texts(1, 100, f"password={WORD}"), "n": 1})}
    read = read_view(stored, "")
    assert json.loads(read[name]) == {"a": REDACTED, "n": 1}
    assert restore_masked(read, stored) == stored
    changed = {name: json.dumps({**json.loads(read[name]), "n": 2})}
    assert REDACTED in changed[name]
    try:
        # What the callers refuse: a mask the stored value does not have.
        assert REDACTED in restore_masked(changed, stored)[name]
    except UnknownMaskError:
        pass
    node = {"id": "a", "type": "t", "params": stored}
    written = {"nodes": [{**node, "params": changed}]}
    assert mcp_masking.restore_definition(written, {"nodes": [node]})[1] == [f"'{name}' of node 'a'"]


def test_a_value_nested_too_deep_to_walk_is_refused_when_it_is_written_back() -> None:
    value: Any = REDACTED
    for _ in range(5_000):
        value = [value]
    with pytest.raises(UnknownMaskError):
        restore_masked({"x": value}, {"x": ["a"]})


# What a mask stands for


@pytest.mark.parametrize(("original", "pieces"), [
    (f'curl -H "Authorization: Token {WORD}" x', {WORD}),
    ('Authorization: Digest username="ada", response="aaaa1111"', {'username="ada", response="aaaa1111"', "aaaa1111",
                                                                  'username="ada", response="aaaa1111'}),
    (f"Cookie: sid={WORD}; lang=en; consent=yes", {WORD}),
    (f"mysql -p{WORD} reads", {WORD}),
    # What a variable holds is not known, so the text beside it counts alone.
    (f'mysql -p$PRE"{WORD}" reads', {f'$PRE"{WORD}"', f'$PRE"{WORD}', WORD}),
    (f"curl -u ada:${{PRE}}'{WORD}'\"$other\" https://h", {f"${{PRE}}'{WORD}'\"$other\"", f"${{PRE}}'{WORD}'\"$other", WORD}),
    # Without one the whole password is known, and its parts are words like any other.
    (f'mysql -paa"{WORD}" reads', {f'aa"{WORD}"', f'aa"{WORD}'}),
])
def test_the_pieces_of_the_forms(original: str, pieces: set[str]) -> None:
    assert masked_pieces(original, redact_value_text(original)) == pieces


def test_the_word_behind_any_scheme_is_a_piece_and_a_word_of_a_sentence_is_none() -> None:
    assert masked_pieces(f"Token {WORD}", REDACTED) == {f"Token {WORD}", WORD}
    assert masked_pieces("two words", REDACTED) == {"two words"}


# Writing back


@pytest.mark.parametrize(("one", "other", "same"), [
    (1, True, False), (0, False, False), (True, True, True), (1, 1.0, True), ("1", 1, False), (None, None, True),
    (float("nan"), float("nan"), True), ({"a": 1, "b": 2}, {"b": 2, "a": 1.0}, True), ({"a": 1}, {"a": True}, False),
    ({"a": 1}, {"b": 1}, False), ([1, [2]], [1, [2]], True), ([1, 2], [2, 1], False), ([0], [False], False), ([1], [1, 1], False),
])
def test_two_json_values_are_the_same_or_not(one: Any, other: Any, same: bool) -> None:
    assert same_value(one, other) is same and same_value(other, one) is same


@pytest.mark.parametrize(("form", "secret"), [*FORMS[::4], *((text, "") for text in WHOLE)])
def test_the_mcp_package_keeps_a_form_written_as_read_and_refuses_it_changed(
    form: str, secret: str, mcp_masking: ModuleType,  # noqa: F811
) -> None:
    stored = {"nodes": [{"id": "a", "type": "t", "params": {"script": form.replace("SECRET", secret), "n": 1}}]}
    read = mcp_masking.mask_definition(stored)
    read["nodes"][0]["params"]["n"] = 2
    definition, refused, _ = mcp_masking.restore_definition(read, stored)
    assert refused == [] and definition["nodes"][0]["params"] == {**stored["nodes"][0]["params"], "n": 2}
    read["nodes"][0]["params"]["script"] += " # changed"
    assert mcp_masking.restore_definition(read, stored)[1] == ["'script' of node 'a'"]
