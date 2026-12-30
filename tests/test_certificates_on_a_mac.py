"""On a Mac the engine takes the list of certificate authorities from certifi.

Python finds /etc/ssl/cert.pem there, whose list lacks newer authorities: the
UCSC genome server could not be reached from any Mac.
"""
from __future__ import annotations

import os
from types import SimpleNamespace

import certifi
import pytest

from bionodulo import cli


@pytest.fixture(autouse=True)
def _own_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    # Set and deleted, so that monkeypatch puts back what was there.
    for name in ("SSL_CERT_FILE", "SSL_CERT_DIR"):
        monkeypatch.setenv(name, "")
        monkeypatch.delenv(name)


def _start_on(monkeypatch: pytest.MonkeyPatch, platform: str) -> str | None:
    monkeypatch.setattr(cli, "sys", SimpleNamespace(platform=platform))
    cli._trust_the_servers_of_today()
    return os.environ.get("SSL_CERT_FILE")


def test_a_mac_gets_the_list_of_certifi(monkeypatch: pytest.MonkeyPatch) -> None:
    assert _start_on(monkeypatch, "darwin") == certifi.where()


@pytest.mark.parametrize("platform", ["linux", "win32"])
def test_other_systems_keep_their_own_list(monkeypatch: pytest.MonkeyPatch, platform: str) -> None:
    assert _start_on(monkeypatch, platform) is None


@pytest.mark.parametrize("name", ["SSL_CERT_FILE", "SSL_CERT_DIR"])
def test_a_list_the_person_has_set_stays(monkeypatch: pytest.MonkeyPatch, name: str) -> None:
    monkeypatch.setenv(name, "/etc/laboratory/certificates")
    _start_on(monkeypatch, "darwin")
    assert os.environ[name] == "/etc/laboratory/certificates"
    assert os.environ.get("SSL_CERT_FILE", "/etc/laboratory/certificates") == "/etc/laboratory/certificates"


def test_the_list_knows_the_authority_of_ucsc() -> None:
    """SSL.com TLS ECC Root CA 2022, behind hgdownload.soe.ucsc.edu since November 2026."""
    with open(certifi.where(), encoding="utf-8") as handle:
        assert "SSL.com TLS ECC Root CA 2022" in handle.read()
