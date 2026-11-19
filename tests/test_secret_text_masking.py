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
import time
from pathlib import Path
from typing import Any

import pytest

from bionodulo.core.credentials import REDACTED, redact_error_text, redact_secret_text
from bionodulo.execution.executor import WorkflowExecutor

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
}


@BOTH
@pytest.mark.parametrize("unit", ADVERSARIAL_COMMANDS.values(), ids=ADVERSARIAL_COMMANDS.keys())
def test_masking_a_long_text_of_command_words_stays_fast(mask: Any, unit: str) -> None:
    # Each of these took seconds to minutes with a pattern that read the rest
    # of the command again from every "curl" or "sshpass" in it.
    text = (unit * (200_000 // len(unit) + 1))[:200_000]
    started = time.perf_counter()
    mask(text)
    assert time.perf_counter() - started < 0.5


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
    RETURN_NAMES = ("dsn",)

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, Any]:
        return {"required": {}, "optional": {}, "hidden": {}}

    async def run(self, context: Any, **_: Any) -> dict[str, Any]:
        return {"outputs": {"dsn": "Server=db;User Id=admin;Password=tiger123;"}}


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
    assert nodes["db"]["output_summary"]["dsn"] == "Server=db;User Id=admin;Password=***;"
