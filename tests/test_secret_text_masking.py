"""Masking secrets in failure reasons and output summaries.

A failure reason is what the user acts on: a checksum mismatch needs both
checksums, a failing request needs its query. It is masked with the rules that
recognise a secret for certain. An output summary also gets the guesses (every
URL query, long random-looking runs). Both mask a value written after a secret
keyword, which no shape rule recognises when it is short.
"""

from __future__ import annotations

import base64
import hashlib
import json
from pathlib import Path
from typing import Any

import pytest

from bionodulo.core.credentials import REDACTED, redact_error_text, redact_secret_text
from bionodulo.execution.executor import WorkflowExecutor
from tests.support.timing import assert_scales_linearly

MD5_EXPECTED = "1c9dcaddfa41027f17cd8f7a82c7293b"
MD5_GOT = "7d2f1b0c3e4a5968778695a4b3c2d1e0"
IMAGE_DIGEST = "sha256:" + hashlib.sha256(b"bwa image").hexdigest()
GITHUB_TOKEN = "ghp_" + "Zx9Qw7Er5Ty3Ui1Op0As2Df4Gh6Jk8"
BASIC_PAYLOAD = base64.b64encode(b"admin:tiger123").decode()

BOTH = pytest.mark.parametrize("mask", [redact_error_text, redact_secret_text], ids=["failure", "summary"])


@BOTH
@pytest.mark.parametrize(
    ("text", "masked"),
    [
        ("mysql --user admin --password hunter2 -h db", "mysql --user admin --password *** -h db"),
        ("mysql --password=hunter2", "mysql --password=***"),
        ("vsearch --db-password 'two words' --threads 4", "vsearch --db-password '***' --threads 4"),
        # An apostrophe inside single quotes ('"'"' or '\''), in a quoted value
        # and in an option quoted together with its value.
        ("mysql --password 'hunter2'\"'\"'s' db", "mysql --password '***' db"),
        ("mysql --password=''\"'\"'hunter2' db", "mysql --password='***' db"),
        ("mysql --password='hunter2'\\''s two' db", "mysql --password='***' db"),
        ("mysql '--password=hunter2'\"'\"'s' db", "mysql '--password=***' db"),
        ("PGPASSWORD='hunter2'\"'\"'s' psql -h db", "PGPASSWORD='***' psql -h db"),
        # An option quoted together with its value as one word, as shlex.quote
        # and the repr of an argument list write it.
        ("mysql '--password=hunter2 two' db", "mysql '--password=***' db"),
        ('mysql "--password=hunter2\'s two" db', 'mysql "--password=***" db'),
        (
            "Command '['mysql', '--password=hunter2 two', 'db']' returned non-zero exit status 1.",
            "Command '['mysql', '--password=***', 'db']' returned non-zero exit status 1.",
        ),
        ("java -Dspring.datasource.password=hunter2 -jar app.jar", "java -Dspring.datasource.password=*** -jar app.jar"),
        # A quoted word that begins NAME=value may be a whole command, which stays.
        ("bash -c 'PGPASSWORD=hunter2 psql -h db'", "bash -c 'PGPASSWORD=*** psql -h db'"),
        (
            "Command 'PGPASSWORD=hunter2 psql -h db' returned non-zero exit status 2.",
            "Command 'PGPASSWORD=*** psql -h db' returned non-zero exit status 2.",
        ),
        # A double-quoted value is read past an escaped quote.
        ('mysql --password "hunter2\\"s two" db', 'mysql --password "***" db'),
        ('{"password": "hunter2\\"x", "retries": 3}', '{"password": "***", "retries": 3}'),
        ("DB_PASSWORD=tiger123", "DB_PASSWORD=***"),
        ("export AWS_SECRET_ACCESS_KEY=abc/def", "export AWS_SECRET_ACCESS_KEY=***"),
        ("Server=db;User Id=admin;Password=tiger123;", "Server=db;User Id=admin;Password=***;"),
        ('{"api_key": "k3y", "retries": 3}', '{"api_key": "***", "retries": 3}'),
        ("Invalid API key: abc123", "Invalid API key: ***"),
        ("api key=abc123", "api key=***"),
        ("passwd: s3cret", "passwd: ***"),
        ("--pwd s3cret", "--pwd ***"),
        ("client secret = abc123", "client secret = ***"),
        ("--token abc123 --verbose", "--token *** --verbose"),
        ("DB_PWD=hunter2", "DB_PWD=***"),
        ("MYSQL_PWD=hunter2 mysql -h db", "MYSQL_PWD=*** mysql -h db"),
        # "Pwd=" with a value that is not a path: ODBC connection strings, R's DBI.
        (
            "Driver={ODBC Driver 17};Server=db;Uid=sa;Pwd=Sup3rSecret;",
            "Driver={ODBC Driver 17};Server=db;Uid=sa;Pwd=***;",
        ),
        ("Server=db;User Id=sa;Pwd=hunter2;", "Server=db;User Id=sa;Pwd=***;"),
        ("pwd=hunter2", "pwd=***"),
        ('PWD = "s3cret"', 'PWD = "***"'),
        # A name that ends in "password" or "passwd" without a separator.
        ("PGPASSWORD=hunter2 psql -h db -U admin genomes", "PGPASSWORD=*** psql -h db -U admin genomes"),
        ("export PGPASSWORD='hunter2 two'", "export PGPASSWORD='***'"),
        ("DBPASSWD=hunter2 ./load.sh", "DBPASSWD=*** ./load.sh"),
        ("userPassword: hunter2", "userPassword: ***"),
        ("tool --dbpassword hunter2 --threads 4", "tool --dbpassword *** --threads 4"),
        ("PASSWORD: hunter2", "PASSWORD: ***"),
        ("spring.datasource.password=hunter2", "spring.datasource.password=***"),
        ("GITHUB_TOKEN: hunter", "GITHUB_TOKEN: ***"),
        ("token: Hunter2abc", "token: ***"),
        ("token=ATG", "token=***"),
        (f"Authorization: Basic {BASIC_PAYLOAD}", "Authorization: Basic ***"),
        (
            f"curl -H 'authorization: basic {BASIC_PAYLOAD}' https://h/x",
            "curl -H 'authorization: basic ***' https://h/x",
        ),
    ],
)
def test_a_value_after_its_secret_keyword_is_masked(mask: Any, text: str, masked: str) -> None:
    assert mask(text) == masked
    assert "hunter2" not in mask(text) and "tiger123" not in mask(text)


@BOTH
@pytest.mark.parametrize(
    "text",
    [
        "token count 5",
        "tokens: 12",
        "max_token_count=5",
        "--no-password --verbose",
        "--token-file /data/token.txt",
        "Unexpected token: '}' in workflow.json",
        "FastQC Basic Statistics: pass",
        "password protected archive could not be opened",
        "Incorrect API key provided: x",
        "aligned 1234567 of 2345678 reads (52.63%)",
        "cannot stat /etc/passwd: Permission denied",
        "parse error: unexpected token: ATG at line 3",
        "invalid token: 'EOF'",
        "pwd: /home/user/work",
        "PWD=/home/user/work OLDPWD=/home",
        ">seq1 pwd=/data/run1 len=100",
        "PWD=C:\\Users\\me\\work",
        "PWD=~/work OLDPWD=./run1",
        "PWD='/data/run 1'",
        "OLDPWD=results MYPWD=x",
        "sudo: a password is required",
        "pg_dump: error: connection failed: no password supplied",
        "curl --user-agent=probe:1 -A x:y https://h/x",
        "tool '--use-token=true' \"--no-password=yes\" '--token-file=/data/my token.txt'",
        "ssh '-p 2222' host 'ls -u'",
        "Access denied for user 'admin'@'10.0.0.5' (using password: YES)",
        "C:\\Users\\me\\.config\\token: Access is denied",
    ],
)
def test_ordinary_text_near_a_keyword_survives(mask: Any, text: str) -> None:
    assert mask(text) == text


@BOTH
@pytest.mark.parametrize(
    ("text", "masked"),
    [
        (
            "curl -u admin:hunter2 https://api.example.org/upload failed (401)",
            "curl -u admin:*** https://api.example.org/upload failed (401)",
        ),
        ("curl --user admin:hunter2 https://h/x", "curl --user admin:*** https://h/x"),
        ("curl --user=admin:hunter2 https://h/x", "curl --user=admin:*** https://h/x"),
        ("curl -sSu admin:hunter2 -o out.bam https://h/x", "curl -sSu admin:*** -o out.bam https://h/x"),
        ("curl -uadmin:hunter2 https://h/x", "curl -uadmin:*** https://h/x"),
        ("curl -u 'admin:hunter2 two' https://h/x", "curl -u 'admin:***' https://h/x"),
        ("curl -X POST https://h:8443/x -u :hunter2", "curl -X POST https://h:8443/x -u :***"),
        ("sshpass -p hunter2 ssh host", "sshpass -p *** ssh host"),
        ("sshpass -phunter2 rsync -a src host:dst", "sshpass -p*** rsync -a src host:dst"),
        ("sshpass -v -p 'hunter2 two' scp a host:b", "sshpass -v -p '***' scp a host:b"),
        # A long command written over several lines.
        (
            "curl -sS \\\n  -u alice:hunter2 \\\n  https://x.org/data.tsv",
            "curl -sS \\\n  -u alice:*** \\\n  https://x.org/data.tsv",
        ),
        (
            "curl -sS \\\r\n  --user alice:hunter2 https://x.org/data.tsv",
            "curl -sS \\\r\n  --user alice:*** https://x.org/data.tsv",
        ),
        ("curl -sS -u \\\n  alice:hunter2 https://x", "curl -sS -u \\\n  alice:*** https://x"),
        ("sshpass \\\n  -p hunter2 rsync -a src host:dst", "sshpass \\\n  -p *** rsync -a src host:dst"),
        ("sshpass -P assword \\\n  -p hunter2 ssh host", "sshpass -P assword \\\n  -p *** ssh host"),
        # A separator inside a quoted argument does not end the command.
        ("curl 'https://x.org/runs/a&b.tsv' -u alice:hunter2", "curl 'https://x.org/runs/a&b.tsv' -u alice:***"),
        (
            "curl -H 'Accept: text/csv; q=0.9' -u alice:hunter2 https://x.org/data",
            "curl -H 'Accept: text/csv; q=0.9' -u alice:*** https://x.org/data",
        ),
        ('curl -H "X: a|b" -u alice:hunter2 https://x', 'curl -H "X: a|b" -u alice:*** https://x'),
        # A quoted password is masked up to its own closing quote.
        ("curl -u \"alice:hunter2's\" https://x", 'curl -u "alice:***" https://x'),
        ("curl -u 'alice:hunter2\"s' https://x", "curl -u 'alice:***' https://x"),
        ('curl -u "alice:hunter2\\"s" https://x', 'curl -u "alice:***" https://x'),
        ('curl -u "al\\"ice:hunter2\'s" https://x', 'curl -u "al\\"ice:***" https://x'),
        ('curl -u alice:"hunter2 two" https://x', "curl -u alice:*** https://x"),
        ("sshpass -p \"hunter2's\" ssh host", 'sshpass -p "***" ssh host'),
        # The proxy's user flag.
        ("curl -x http://proxy:3128 -U bob:hunter2 https://h/x", "curl -x http://proxy:3128 -U bob:*** https://h/x"),
        ("curl --proxy-user bob:hunter2 https://h/x", "curl --proxy-user bob:*** https://h/x"),
        ("curl --proxy-user='bob:hunter2 two' https://h/x", "curl --proxy-user='bob:***' https://h/x"),
        # An apostrophe inside single quotes, as shlex.quote writes it and as
        # written by hand: the password ends where its shell word ends.
        ("curl -u 'alice:hunter2'\"'\"'s' https://x", "curl -u 'alice:***' https://x"),
        ("curl -u 'alice:'\"'\"'hunter2' https://x", "curl -u 'alice:***' https://x"),
        ("curl -u 'alice:hunter2'\"'\"'' https://x", "curl -u 'alice:***' https://x"),
        ("curl -u 'alice:hunter2'\\''s two' https://x", "curl -u 'alice:***' https://x"),
        ("sshpass -p 'hunter2'\"'\"'s' ssh host", "sshpass -p '***' ssh host"),
        ("sshpass -p ''\"'\"'hunter2' ssh host", "sshpass -p '***' ssh host"),
        ("curl -u 'o'\"'\"'brien:hunter2 two' https://x", "curl -u 'o'\"'\"'brien:***' https://x"),
        # The flag quoted together with its value as one word.
        ("curl '--user=alice:hunter2 two' https://x", "curl '--user=alice:***' https://x"),
        ("curl -sS '-ualice:hunter2'\"'\"'s' https://x", "curl -sS '-ualice:***' https://x"),
        ("curl '--proxy-user=bob:hunter2!' https://x", "curl '--proxy-user=bob:***' https://x"),
        ("sshpass '-phunter2 two' ssh host", "sshpass '-p***' ssh host"),
        ("sshpass -v '-phunter2'\"'\"'s' ssh host", "sshpass -v '-p***' ssh host"),
        # pixi runs a shell command as one quoted argument of bash -c.
        (
            "pixi run -e qc -- bash -c 'curl -H '\"'\"'X: a;b'\"'\"' -u alice:hunter2 https://x'",
            "pixi run -e qc -- bash -c 'curl -H '\"'\"'X: a;b'\"'\"' -u alice:*** https://x'",
        ),
    ],
)
def test_a_password_given_to_curl_or_sshpass_on_its_own_flag_is_masked(mask: Any, text: str, masked: str) -> None:
    assert mask(text) == masked
    assert "hunter2" not in mask(text)


@BOTH
@pytest.mark.parametrize(
    "text",
    [
        "samtools view -u -b in.bam chr1:100-200",
        "bwa mem -p ref.fa reads_interleaved.fq",
        "cut -d: -f1 -p samples.txt",
        "kaiju -t nodes.dmp -u -p 4",
        "mkdir -p /data/out",
        "ssh -p 22 host",
        "curl -u admin https://h:8443/x asked for a password",
        "curl -o out.bam https://h/x && samtools view -u -b out.bam chr1:100-200",
        "curl -s https://h/x | samtools view -u - chr1:100-200",
        "sshpass -f /run/secrets/pw ssh -p 22 host",
        "sshpass -e ssh -p 22 host",
        # An apostrophe in a message does not join the lines after it.
        "curl: (6) can't resolve host x.org\nsamtools view -u in.bam chr1:1-2",
        "curl -o 'a b.bam' https://h/x\nsort -u -t: -k1,1 ids.txt",
    ],
)
def test_minus_u_and_minus_p_of_other_tools_survive(mask: Any, text: str) -> None:
    assert mask(text) == text


@BOTH
def test_every_password_flag_of_one_curl_command_is_masked(mask: Any) -> None:
    text = "curl -u admin:hunter2 https://h/a -u backup:tiger3 https://h/b | samtools view -u x chr1:1-2"
    assert mask(text) == "curl -u admin:*** https://h/a -u backup:*** https://h/b | samtools view -u x chr1:1-2"


ADVERSARIAL_COMMANDS = {
    "curl words": "curl ",
    "curl options without a user": "curl -x ",
    "user flags without a password": "curl -u admin ",
    "user flags of another command": "curl x; samtools -u a:b ",
    "an unclosed quoted user": "curl -u 'admin ",
    "sshpass words": "sshpass ",
    "sshpass options without -p": "sshpass -f ",
    "line continuations": "curl \\\n ",
    "continued user flags without a password": "curl \\\n -u \\\n admin ",
    "unclosed double quotes": 'curl -H "a ',
    "escaped double quotes": 'curl -u "a:\\"',
    "quoted separators": "curl 'a;b|c&d' -u a ",
    "apostrophes on every line": "can't curl\n",
    "a dotted name": "a.b-c_d.",
    "keyword-like paths": "/etc/passwd: /tok/token: ",
    "sshpass continued options": "sshpass \\\n -P x ",
    "apostrophes inside single quotes": "curl -u 'a:b'\"'\"'c' ",
    "an unfinished apostrophe inside single quotes": "curl -u 'a:b'\"x ",
    "escaped apostrophes inside single quotes": "curl -u 'a:b'\\''c' ",
    "a quoted value and a double-quoted word": "--password 'x'\"y\" ",
    "a bare value and an unfinished apostrophe": "password=a'\"b ",
    "sshpass and an unfinished apostrophe": "sshpass -p 'a'\\",
    "backslashes after a quoted value": "password='a'\\\\",
    "proxy user flags without a password": "curl -U a ",
    "unfinished quoted options": "'--password=a ",
    "unfinished double-quoted options": '"--token=a ',
    "unfinished quoted user flags": "curl '-ua:b ",
    "quoted user flags without a password": "curl '--user=a' ",
    "unfinished quoted sshpass passwords": "sshpass '-pa ",
    "an unfinished double-quoted value": 'password="a ',
    "escapes in a double-quoted value": 'token="a\\"',
    "a long word": "a",
    "words that end in password": "xpassword",
    "names that end in password": "apassword bpasswd=",
    "names without a value": "pwd=,",
    "values in escaped quotes": 'token=\\"a',
    "members in escaped quotes": 'token\\":a,',
    "authorization headers": 'Authorization: "a ',
    "set-cookie headers": "Set-Cookie:",
    "a cookie header without a break": "Cookie: a=b;",
    "addresses in a list": "https://a,",
    "addresses behind a query": ";https://a?b=",
    "commands with a password": "mysql -pa; ",
    "words of one command": "mysql 'a'",
    "scripts in scripts": "bash -c 'mysql \"mysql -pa\"' ",
}


@BOTH
@pytest.mark.parametrize("unit", ADVERSARIAL_COMMANDS.values(), ids=ADVERSARIAL_COMMANDS.keys())
def test_masking_a_long_text_of_command_words_stays_fast(mask: Any, unit: str) -> None:
    # Each of these took seconds to minutes with a pattern that read the rest
    # of the command again from every "curl" or "sshpass" in it.
    def text_of(length: int) -> str:
        return (unit * (length // len(unit) + 1))[:length]

    assert_scales_linearly(mask, text_of, large=200_000)


@pytest.mark.parametrize(
    "text",
    [
        f"checksum mismatch for hg38.fa.gz: expected {MD5_EXPECTED}, got {MD5_GOT}",
        "HTTP 404 for https://eutils.ncbi.nlm.nih.gov/entrez/eutils/efetch.fcgi?db=nuccore&id=NM_000546.6&rettype=fasta",
        "HTTP 500 for https://www.ebi.ac.uk/ena/portal/api/filereport?accession=PRJNA1&result=read_run;fields=fastq_ftp",
        "could not open /scratch/work/3a/9f8e7d6c5b4a39281706f5e4d3c2b1a0ffeeddcc/genomeDir/SA: No such file",
        f"manifest for quay.io/biocontainers/bwa@{IMAGE_DIGEST} not found",
        "nextflow work dir work/a1/b2c3d4e5f60718293a4b5c6d7e8f90 missing",
        "commit cfd4d38c1f0e2a3b4c5d6e7f8091a2b3c4d5e6f7 is not on the remote",
        "https://example.org/search?keyword=kinase&page=2 returned nothing",
    ],
)
def test_a_failure_reason_keeps_checksums_plain_queries_and_paths(text: str) -> None:
    assert redact_error_text(text) == text


def test_an_output_summary_still_masks_random_looking_runs_and_every_query() -> None:
    text = f"expected {MD5_EXPECTED}, got {MD5_GOT}"
    assert redact_secret_text(text) == f"expected {REDACTED}, got {REDACTED}"
    assert redact_secret_text("https://h/efetch.fcgi?db=nuccore&id=1") == f"https://h/efetch.fcgi?{REDACTED}"


@pytest.mark.parametrize(
    ("text", "masked"),
    [
        (f"push failed: {GITHUB_TOKEN} rejected", "push failed: *** rejected"),
        (
            "curl -H 'Authorization: Bearer abcdef0123456789' https://api.example",
            "curl -H 'Authorization: ***' https://api.example",
        ),
        (
            "cannot reach postgres://admin:hunter2@db.internal:5432/app",
            "cannot reach postgres://***@db.internal:5432/app",
        ),
        (
            "HTTP 403 for https://bucket.s3.amazonaws.com/r.bam?X-Amz-Algorithm=AWS4-HMAC-SHA256"
            "&X-Amz-Credential=AKIAEXAMPLE%2F20261118&X-Amz-Signature=0a1b2c3d4e5f",
            "HTTP 403 for https://bucket.s3.amazonaws.com/r.bam?***",
        ),
        (
            "HTTP 403 for https://acct.blob.core.windows.net/c/r.bam?sv=2022-11-02&sig=abc%2Bdef",
            "HTTP 403 for https://acct.blob.core.windows.net/c/r.bam?***",
        ),
        (
            "HTTP 403 for https://storage.googleapis.com/b/o?X-Goog-Signature=ab12",
            "HTTP 403 for https://storage.googleapis.com/b/o?***",
        ),
        (
            "HTTP 429 for https://eutils.ncbi.nlm.nih.gov/efetch.fcgi?db=nuccore&api_key=" + MD5_EXPECTED,
            "HTTP 429 for https://eutils.ncbi.nlm.nih.gov/efetch.fcgi?***",
        ),
        (
            "HTTP 401 for https://api.example.org/v1/runs?access_token=abc&page=1",
            "HTTP 401 for https://api.example.org/v1/runs?***",
        ),
        (
            "HTTP 401 for https://maps.example.com/tile?key=AIzaSyA1b2C3d4E5f6G7h8I9j0KlMnOpQrStUvW",
            "HTTP 401 for https://maps.example.com/tile?***",
        ),
    ],
)
def test_a_failure_reason_masks_what_is_certainly_a_secret(text: str, masked: str) -> None:
    assert redact_error_text(text) == masked


# Failure text as bioinformatics tools and their helpers write it, with the
# reason the run stores for it: everything a user acts on stays, every secret
# goes. An entry without a second text is stored unchanged.
TOOL_FAILURES = {
    "samtools open": ('[E::hts_open_format] Failed to open file "/data/run1/sample.bam" : No such file or directory',),
    "samtools memory": ("samtools sort: couldn't allocate memory for bam_mem",),
    "bwa index": ("[E::bwa_idx_load_from_disk] fail to locate the index files",),
    "bcftools contig": (
        "[W::vcf_parse] Contig 'chrUn_KI270742v1' is not defined in the header. (Quick workaround: index the file with tabix.)",
    ),
    "STAR genome": (
        "EXITING because of FATAL ERROR: could not open genome file /ref/STAR_index//genomeParameters.txt",
    ),
    "nextflow process": (
        "ERROR ~ Error executing process > 'ALIGN (sample1)'\n"
        "Caused by:\n  Process `ALIGN (sample1)` terminated with an error exit status (137)\n"
        "Command executed:\n  bwa mem -t 8 ref.fa r1.fq r2.fq > out.sam\n"
        "Work dir:\n  /scratch/work/3a/9f8e7d6c5b4a39281706f5e4d3c2b1",
    ),
    "nextflow token": (
        "export TOWER_ACCESS_TOKEN=a1b2c3d4e5 && nextflow run nf-core/rnaseq -with-tower",
        "export TOWER_ACCESS_TOKEN=*** && nextflow run nf-core/rnaseq -with-tower",
    ),
    "snakemake rule": (
        "Error in rule align:\n    jobid: 3\n    output: results/sample1.bam\n    shell:\n"
        "        bwa mem ref.fa reads.fq | samtools sort -o results/sample1.bam\n"
        "        (one of the commands exited with non-zero exit code; note that snakemake uses bash strict mode!)",
    ),
    "conda channel": (
        "PackagesNotFoundError: The following packages are not available from current channels:\n  - bwa=0.7.99",
    ),
    "pip permission": (
        "ERROR: Could not install packages due to an OSError: [Errno 13] Permission denied: "
        "'/usr/lib/python3/dist-packages/token.py'",
    ),
    "pip private index": (
        "ERROR: No matching distribution found for mylib (index https://bob:s3cr3t@pypi.example.org/simple)",
        "ERROR: No matching distribution found for mylib (index https://***@pypi.example.org/simple)",
    ),
    "wget password": (
        "wget --user=admin --password=hunter2 https://ftp.example.org/hg38.fa.gz\n"
        "HTTP request sent, awaiting response... 401 Unauthorized",
        "wget --user=admin --password=*** https://ftp.example.org/hg38.fa.gz\n"
        "HTTP request sent, awaiting response... 401 Unauthorized",
    ),
    "wget resolve": (
        "--2026-11-23 10:00:00--  https://ftp.ensembl.org/pub/release-110/fasta/homo_sapiens/dna/"
        "Homo_sapiens.GRCh38.dna.primary_assembly.fa.gz\nResolving ftp.ensembl.org... failed: Name or service not known.",
    ),
    "curl continued": (
        "curl -fsS \\\n  -u alice:hunter2 \\\n  'https://x.org/api?db=nuccore&id=NM_000546.6'\n"
        "curl: (22) The requested URL returned error: 401",
        "curl -fsS \\\n  -u alice:*** \\\n  'https://x.org/api?db=nuccore&id=NM_000546.6'\n"
        "curl: (22) The requested URL returned error: 401",
    ),
    "curl query first": (
        "curl 'https://eutils.ncbi.nlm.nih.gov/efetch.fcgi?db=nuccore&id=1' -u alice:hunter2\n"
        "curl: (22) The requested URL returned error: 401",
        "curl 'https://eutils.ncbi.nlm.nih.gov/efetch.fcgi?db=nuccore&id=1' -u alice:***\n"
        "curl: (22) The requested URL returned error: 401",
    ),
    "aws forbidden": (
        "fatal error: An error occurred (403) when calling the HeadObject operation: Forbidden",
    ),
    "aws secret": (
        "AWS_SECRET_ACCESS_KEY=abc/def aws s3 cp s3://bucket/reads.fq.gz .",
        "AWS_SECRET_ACCESS_KEY=*** aws s3 cp s3://bucket/reads.fq.gz .",
    ),
    "gsutil denied": (
        "AccessDeniedException: 403 user@example.org does not have storage.objects.get access to the "
        "Google Cloud Storage object.",
    ),
    "ssh refused": ("ssh: connect to host login.hpc.example.org port 22: Connection refused",),
    "sshpass rsync": (
        "sshpass -p hunter2 rsync -e 'ssh -p 2222' -a results/ user@hpc:/archive/\n"
        "Permission denied, please try again.",
        "sshpass -p *** rsync -e 'ssh -p 2222' -a results/ user@hpc:/archive/\n"
        "Permission denied, please try again.",
    ),
    "mysql denied": (
        "MYSQL_PWD=hunter2 mysql -h db -u admin genomes\n"
        "ERROR 1045 (28000): Access denied for user 'admin'@'10.0.0.5' (using password: YES)",
        "MYSQL_PWD=*** mysql -h db -u admin genomes\n"
        "ERROR 1045 (28000): Access denied for user 'admin'@'10.0.0.5' (using password: YES)",
    ),
    "psql auth": (
        'psql: error: connection to server at "db.internal" (10.0.0.5), port 5432 failed: '
        'FATAL:  password authentication failed for user "admin"',
    ),
    "psql url": (
        "psql postgresql://admin:hunter2@db.internal:5432/genomes -c 'select 1'",
        "psql postgresql://***@db.internal:5432/genomes -c 'select 1'",
    ),
    "psql environment": (
        "PGPASSWORD=hunter2 psql -h db.internal -U admin genomes -c 'select 1'\n"
        'psql: error: FATAL:  password authentication failed for user "admin"',
        "PGPASSWORD=*** psql -h db.internal -U admin genomes -c 'select 1'\n"
        'psql: error: FATAL:  password authentication failed for user "admin"',
    ),
    "bash cd": ("/bin/bash: line 3: cd: /data/run1: No such file or directory\npwd: /home/user/work",),
    "parser": ("parse error: unexpected token: ATG at line 3 of samples.json",),
    "passwd file": ("cannot stat /etc/passwd: Permission denied",),
}


@pytest.mark.parametrize("failure", TOOL_FAILURES.values(), ids=TOOL_FAILURES.keys())
def test_a_tool_failure_keeps_what_the_user_needs_and_loses_its_secrets(failure: tuple[str, ...]) -> None:
    text, stored = failure[0], failure[-1]
    assert redact_error_text(text) == stored
    for secret in ("hunter2", "s3cr3t", "a1b2c3d4e5", "abc/def"):
        assert secret not in redact_error_text(text)


class _Download:
    RETURN_TYPES = ("STRING",)
    RETURN_NAMES = ("path",)

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, Any]:
        return {"required": {}, "optional": {}, "hidden": {}}

    async def run(self, context: Any, **_: Any) -> dict[str, Any]:
        raise RuntimeError(
            f"checksum mismatch for hg38.fa.gz: expected {MD5_EXPECTED}, got {MD5_GOT} "
            "(wget --user admin --password hunter2 https://ftp.example.org/hg38.fa.gz?release=110)"
        )


class _Connect:
    RETURN_TYPES = ("STRING",)
    # An output named for what it is (dsn) is masked whole by its name; this one is read by the text rules.
    RETURN_NAMES = ("connection",)

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, Any]:
        return {"required": {}, "optional": {}, "hidden": {}}

    async def run(self, context: Any, **_: Any) -> dict[str, Any]:
        return {"outputs": {"connection": "Server=db;User Id=admin;Password=tiger123;"}}


class _Registry:
    def get(self, node_type: str) -> type | None:
        return {"download": _Download, "connect": _Connect}.get(node_type)


@pytest.mark.asyncio
async def test_run_metadata_keeps_the_checksums_of_a_failure_and_masks_its_password(tmp_path: Path) -> None:
    executor = WorkflowExecutor(workspace_dir=tmp_path, cache_dir=tmp_path / "cache", registry=_Registry())
    workflow = {
        "nodes": [{"id": "dl", "type": "download"}, {"id": "db", "type": "connect"}],
        "edges": [],
    }

    result = await executor.execute("run", workflow, force=True, options={"stop_on_error": False})

    assert result["status"] == "failed"
    stored_text = (tmp_path / "runs" / "run" / "run_metadata.json").read_text(encoding="utf-8")
    assert "hunter2" not in stored_text and "tiger123" not in stored_text
    nodes = json.loads(stored_text)["nodes"]
    error = nodes["dl"]["error"]
    assert f"expected {MD5_EXPECTED}, got {MD5_GOT}" in error
    assert "--password *** https://ftp.example.org/hg38.fa.gz?release=110" in error
    assert nodes["db"]["output_summary"]["connection"] == "Server=db;User Id=admin;Password=***;"
