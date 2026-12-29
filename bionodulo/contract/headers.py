"""Header names and token prefixes that decide how a request is authenticated."""

from __future__ import annotations

PROXY_SECRET_HEADER = "X-Bionodulo-Session"
"""The website's editor proxy proves itself to the shared editor backend with this header."""

ASSISTANT_AUTHORIZATION_HEADER = "X-Bionodulo-Authorization"
"""The bearer the editor proxy mints for one hosted assistant turn; the browser's own value is never trusted."""

TEAM_HEADER = "X-Team-Id"
"""Selects one of the caller's teams on a website request; membership is checked every time."""

OAUTH_ACCESS_TOKEN_PREFIX = "oat_"
"""An opaque OAuth access token of the desktop app or an MCP client."""

INVITE_TOKEN_PREFIX = "bni_"
"""A share-link invite, redeemed through POST /api/collab/join."""

INVITE_SESSION_PREFIX = "bns_"
"""A redeemed invite: a guest's renewal credential for POST /api/collab/token."""
