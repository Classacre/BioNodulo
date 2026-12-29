"""The OCI resolver only ever talks to public registries over HTTPS.

The image name comes from a CWL document somebody else wrote, and the registry
it names can redirect anywhere.
"""

from __future__ import annotations

from email.message import Message

import pytest

from bionodulo.nodes.contract.cwl_oci import CwlOciImportError, canonical_image
from bionodulo.nodes.contract.environments import ExecutionPlatform
from bionodulo.nodes.generation import oci, source_links
from bionodulo.nodes.generation.oci import OciResolutionError, resolve_oci_pull


@pytest.mark.parametrize("image", [
    "169.254.169.254/x:latest",
    "localhost:5000/x:v1",
    "127.0.0.1/x",
    "10.0.0.5:5000/team/x",
    "127.1/x",
    "0x7f.0.0.1/x",
    "registry:5000/x",
    "a.localhost/x",
    "nas.local/x",
    "box.internal:5000/x",
])
def test_an_address_or_a_local_name_is_not_a_registry(image: str) -> None:
    with pytest.raises(CwlOciImportError, match="public host name"):
        canonical_image(image)

    def never(url: str, accept: str) -> bytes:
        raise AssertionError(f"asked for {url}")

    with pytest.raises(OciResolutionError, match="public host name"):
        resolve_oci_pull(image, platform=ExecutionPlatform.LINUX_AMD64, fetch=never)


@pytest.mark.parametrize(("image", "repository"), [
    ("quay.io/biocontainers/samtools:1.0", "quay.io/biocontainers/samtools"),
    ("ubuntu:24.04", "registry-1.docker.io/library/ubuntu"),
    ("biowardrobe2/samtools:v1.4", "registry-1.docker.io/biowardrobe2/samtools"),
    ("registry.example.org:5000/x", "registry.example.org:5000/x"),
])
def test_public_registries_are_still_accepted(image: str, repository: str) -> None:
    assert canonical_image(image)[0] == repository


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
        self.requests: list[tuple[str, int, str, str | None]] = []
        network = self

        class Connection:
            def __init__(self, host: str, address: str, timeout: float, port: int) -> None:
                assert address == "93.184.215.14"
                self.host, self.port = host, port

            def request(self, method: str, path: str, headers: dict[str, str]) -> None:
                network.requests.append((self.host, self.port, path, headers.get("Authorization")))
                self.url = f"https://{self.host}{path}"

            def getresponse(self) -> _Response:
                return network.answers[self.url].pop(0)

            def close(self) -> None:
                pass

        monkeypatch.setattr(oci, "connect_pinned", Connection)
        monkeypatch.setattr(oci, "public_address", lambda host: "93.184.215.14")


def _redirect(location: str, status: int = 307) -> _Response:
    return _Response(status, {"Location": location}, b"")


def test_a_redirect_to_plain_http_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    network = _Network(monkeypatch, {"https://registry.example.org/v2/x": [_redirect("http://cdn.example.org/blob")]})

    with pytest.raises(OciResolutionError, match="requires credential-free HTTPS"):
        oci._public_fetch("https://registry.example.org/v2/x", "application/json")

    assert [request[0] for request in network.requests] == ["registry.example.org"]


@pytest.mark.parametrize("location", [
    "https://metadata.internal.example/latest",
    "https://169.254.169.254/latest",
])
def test_a_redirect_to_a_private_address_is_never_connected(
    monkeypatch: pytest.MonkeyPatch, location: str
) -> None:
    network = _Network(monkeypatch, {"https://registry.example.org/v2/x": [_redirect(location)]})
    # The real check, against a resolver that answers with a private address for the target.
    monkeypatch.setattr(oci, "public_address", source_links.public_address)
    monkeypatch.setattr(
        source_links.socket, "getaddrinfo",
        lambda host, port, **_kwargs: [(None, None, None, None, (
            "93.184.215.14" if host == "registry.example.org" else "169.254.169.254", port,
        ))],
    )

    with pytest.raises(OciResolutionError, match="not public"):
        oci._public_fetch("https://registry.example.org/v2/x", "application/json")

    assert len(network.requests) == 1


def test_a_token_is_fetched_and_not_passed_on_to_a_storage_host(monkeypatch: pytest.MonkeyPatch) -> None:
    challenge = 'Bearer realm="https://auth.example.org/token",service="registry",scope="repository:x:pull"'
    network = _Network(monkeypatch, {
        "https://registry.example.org/v2/x": [
            _Response(401, {"WWW-Authenticate": challenge}, b""),
            _redirect("https://storage.example.org/blob?signature=1"),
        ],
        "https://auth.example.org/token?service=registry&scope=repository%3Ax%3Apull": [
            _Response(200, {}, b'{"token": "anonymous"}'),
        ],
        "https://storage.example.org/blob?signature=1": [_Response(200, {}, b"the blob")],
    })

    assert oci._public_fetch("https://registry.example.org:443/v2/x", "application/json") == b"the blob"

    assert [(host, port, authorization) for host, port, _path, authorization in network.requests] == [
        ("registry.example.org", 443, None),
        ("auth.example.org", 443, None),
        ("registry.example.org", 443, "Bearer anonymous"),
        ("storage.example.org", 443, None),
    ]


@pytest.mark.parametrize(("answers", "message"), [
    ([_Response(404, {}, b"")], "HTTP 404"),
    ([_Response(307, {}, b"")], "without a Location"),
    ([_redirect("https://registry.example.org/v2/x")] * 6, "redirected too often"),
    ([_Response(401, {"WWW-Authenticate": 'Bearer realm="http://auth.example.org",service="r"'}, b"")],
     "supported anonymous Bearer challenge"),
])
def test_other_answers_end_the_lookup(
    monkeypatch: pytest.MonkeyPatch, answers: list[_Response], message: str
) -> None:
    _Network(monkeypatch, {"https://registry.example.org/v2/x": list(answers)})

    with pytest.raises(OciResolutionError, match=message):
        oci._public_fetch("https://registry.example.org/v2/x", "application/json")


def test_the_checked_address_is_dialled_on_the_registry_port(monkeypatch: pytest.MonkeyPatch) -> None:
    dialled = []

    def dial(target: tuple[str, int], timeout: float) -> None:
        dialled.append(target)
        raise OSError("no network in a test")

    monkeypatch.setattr(source_links.socket, "create_connection", dial)
    monkeypatch.setattr(oci, "public_address", lambda host: "93.184.215.14")

    with pytest.raises(OciResolutionError, match="network error"):
        oci._public_fetch("https://registry.example.org:5000/v2/x", "application/json")

    assert dialled == [("93.184.215.14", 5000)]
