"""One malformed address from a registry ends that image's lookup, not the whole audit.

A registry answers with a redirect or a token address such as ``https://[bad``.
Reading it raises a plain ValueError, which the audit does not catch where it
calls the resolver, so an operator auditing many images lost the report for all
of them. No request is ever made to such an address.
"""

from __future__ import annotations

import hashlib
import json
from email.message import Message
from pathlib import Path

import pytest

from bionodulo.nodes.contract.environments import ExecutionPlatform
from bionodulo.nodes.generation import oci
from bionodulo.nodes.generation import oci_audit as audit
from bionodulo.nodes.generation.oci import OciResolution, OciResolutionError

BAD = "https://[bad"


class _Response:
    def __init__(self, status: int, headers: dict[str, str], body: bytes) -> None:
        self.status = status
        self.headers = Message()
        for name, value in headers.items():
            self.headers[name] = value
        self.body = body

    def read(self, limit: int) -> bytes:
        return self.body[:limit]


class _Network:
    """Registry hosts that answer from a script; records every request made to them."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch, answers: dict[str, list[_Response]]) -> None:
        self.answers = answers
        self.requests: list[str] = []
        network = self

        class Connection:
            def __init__(self, host: str, address: str, timeout: float, port: int) -> None:
                assert address == "93.184.215.14"
                self.host, self.port = host, port

            def request(self, method: str, path: str, headers: dict[str, str]) -> None:
                network.requests.append(f"https://{self.host}{path}")
                self.url = f"https://{self.host}{path}"

            def getresponse(self) -> _Response:
                return network.answers[self.url].pop(0)

            def close(self) -> None:
                pass

        monkeypatch.setattr(oci, "connect_pinned", Connection)
        monkeypatch.setattr(oci, "public_address", lambda host: "93.184.215.14")


def test_a_redirect_to_an_unreadable_address_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    network = _Network(monkeypatch, {
        "https://registry.example.org/v2/x": [_Response(307, {"Location": BAD}, b"")],
    })

    with pytest.raises(OciResolutionError, match="address that cannot be read"):
        oci._public_fetch("https://registry.example.org/v2/x", "application/json")

    assert network.requests == ["https://registry.example.org/v2/x"]


def test_a_token_address_that_cannot_be_read_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    challenge = f'Bearer realm="{BAD}",service="registry"'
    network = _Network(monkeypatch, {
        "https://registry.example.org/v2/x": [_Response(401, {"WWW-Authenticate": challenge}, b"")],
    })

    with pytest.raises(OciResolutionError, match="address that cannot be read"):
        oci._public_fetch("https://registry.example.org/v2/x", "application/json")

    assert network.requests == ["https://registry.example.org/v2/x"]


def test_the_refusal_never_names_the_address(monkeypatch: pytest.MonkeyPatch) -> None:
    # A token address holds a credential, so only the kind of fault is said.
    challenge = f'Bearer realm="{BAD}?token=Kq8Wj5xAbCdEf",service="registry"'
    _Network(monkeypatch, {"https://registry.example.org/v2/x": [_Response(401, {"WWW-Authenticate": challenge}, b"")]})

    with pytest.raises(OciResolutionError) as raised:
        oci._public_fetch("https://registry.example.org/v2/x", "application/json")

    assert "bad" not in str(raised.value) and "Kq8Wj5x" not in str(raised.value)


def _source(pull: str) -> bytes:
    return json.dumps({
        "cwlVersion": "v1.2", "class": "CommandLineTool", "baseCommand": "tool",
        "requirements": [{"class": "DockerRequirement", "dockerPull": pull}],
        "inputs": {"reads": {"type": "File", "inputBinding": {"position": 1}}},
        "outputs": {"result": {"type": "File", "outputBinding": {"glob": "output.fa"}}},
    }).encode()


def test_the_audit_reports_the_other_images(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    sources = {"broken.cwl": _source("example.org/broken:v1"), "fine.cwl": _source("example.org/fine:v1")}
    entries = []
    for descriptor, source in sources.items():
        (tmp_path / descriptor).write_bytes(source)
        entries.append({
            "descriptor": descriptor,
            "source_uri": f"https://example.org/{descriptor}",
            "source_sha256": "sha256:" + hashlib.sha256(source).hexdigest(),
            "status": "unsupported", "reason": "no machine-readable SoftwareRequirement",
        })
    coverage = {"source": {"tracked_cwl_descriptors": len(entries)}, "candidates": entries}

    def resolve(pull: str, *, platform: ExecutionPlatform) -> OciResolution:
        if "broken" in pull:
            # What the resolver raises for an address it cannot read.
            raise OciResolutionError("OCI registry sent an address that cannot be read (ValueError)")
        return OciResolution(
            source_pull=pull,
            image_index="example.org/fine@sha256:" + "a" * 64,
            image_platform="example.org/fine@sha256:" + "b" * 64,
            platform=platform,
            index_media_type="application/vnd.oci.image.index.v1+json",
            manifest_media_type="application/vnd.oci.image.manifest.v1+json",
            config_digest="sha256:" + "c" * 64,
        )

    monkeypatch.setattr(audit, "resolve_oci_pull", resolve)

    report = audit.audit_oci_coverage(coverage, tmp_path, resolve_all=True)

    assert report["counts"] == {"oci_resolution_failed": 1, "oci_source_only_unverified": 1}
    broken, fine = report["records"]
    assert broken["oci_reason"] == "OCI registry sent an address that cannot be read (ValueError)"
    assert fine["resolution"]["image_platform"].endswith("b" * 64)
