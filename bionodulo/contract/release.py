"""Which release of the application a backend is, as GET /api/health reports it."""

from __future__ import annotations

from typing import Literal

from pydantic import Field

from bionodulo.contract._base import ContractModel, example

CONTRACT_VERSION = 1
"""Rises when a field of this contract changes meaning or disappears; new fields and models do not raise it."""


class HealthInfo(ContractModel):
    """The answer of GET /api/health: the backend is up, and which release it runs."""

    model_config = example({
        "status": "ok",
        "version": "0.1.1a10",
        "commit": "fd934616a3c2e1b0d9f8e7c6b5a4f3e2d1c0b9a8",
        "catalog_digest": "sha256:175e6cfe88f62fd7c2a658b9214c839ee7e473547b561bbf4f679446de35ed95",
        "contract_version": 1,
    })

    status: Literal["ok"]
    version: str = Field(description="The application version (bionodulo.__version__).")
    commit: str | None = Field(
        description="The commit the backend was built from (BIONODULO_APP_COMMIT); null when the build does not say.",
    )
    catalog_digest: str | None = Field(description="Digest of the node catalogue the backend serves; null when unknown.")
    contract_version: int = Field(description="CONTRACT_VERSION of the backend.")
