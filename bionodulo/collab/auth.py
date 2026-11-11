"""JWT authentication system for collaborative editing.

Provides token creation, validation, and WebSocket query-parameter
extraction. The secret key is read lazily from ``BIONODULO_JWT_SECRET`` or
from a per-workspace secret file in the BioNodulo state directory
(``BIONODULO_STATE_DIR``, default ``~/.bionodulo``), never from inside the
workspace, whose files the API and the assistant can read.

Token payload
-------------
- ``sub``: user_id (opaque string)
- ``name``: human-readable display name
- ``role``: one of ``owner``, ``editor``, ``viewer``, ``commenter``
- ``iat``: issued-at Unix timestamp
- ``exp``: expiration Unix timestamp
- ``scope``: optional; ``collab`` marks a guest token issued for an invite

Usage
-----
>>> from bionodulo.collab.auth import create_token, validate_token
>>> token = create_token("user-123", "Alice", "editor")
>>> payload = validate_token(token)
>>> payload["sub"]
'user-123'
"""

from __future__ import annotations

import hashlib
import logging
import os
import secrets
import time
import uuid
from pathlib import Path
from typing import Any

import jwt
from fastapi_users.jwt import decode_jwt, generate_jwt

logger = logging.getLogger(__name__)

JWT_ALGORITHM = "HS256"
JWT_AUDIENCE = "bionodulo:auth"
DEFAULT_EXPIRY_HOURS = 24
#: ``scope`` claim of a token minted for a guest who joined through an invite.
COLLAB_GUEST_SCOPE = "collab"
OIDC_ISSUER = os.environ.get("BIONODULO_OIDC_ISSUER", "").rstrip("/")
OIDC_AUDIENCE = os.environ.get("BIONODULO_OIDC_AUDIENCE", JWT_AUDIENCE)
OIDC_JWKS_URL = os.environ.get("BIONODULO_OIDC_JWKS_URL", "")
_OIDC_JWKS_CLIENT: jwt.PyJWKClient | None = None
_JWT_SECRET_CACHE: str | None = None
_LEGACY_WORKSPACE_SECRET_NAME = ".bionodulo_jwt_secret"


def _state_dir() -> Path:
    """Per-user directory for machine-local state that must stay out of workspaces."""
    configured = os.environ.get("BIONODULO_STATE_DIR", "").strip()
    return Path(configured) if configured else Path.home() / ".bionodulo"


def _jwt_secret_path(workspace_root: Path) -> Path:
    # normcase: the same Windows workspace may be spelled with a different case.
    key = os.path.normcase(str(workspace_root))
    digest = hashlib.sha256(key.encode("utf-8")).hexdigest()[:16]
    return _state_dir() / f"jwt-{digest}.secret"


def _read_secret(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8").strip()
    except FileNotFoundError:
        return ""
    except OSError as exc:
        logger.warning("Could not read JWT secret file %s: %s", path, exc)
        return ""


def _write_secret(path: Path, value: str) -> str:
    """Create *path* with mode 0600 and return the secret it holds.

    When another process created the file first, its value wins so every
    server on the workspace signs with the same key. An existing empty file
    (an interrupted earlier write) is replaced.
    """
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    try:
        fd = os.open(str(path), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        existing = _read_secret(path)
        if existing:
            return existing
        fd = os.open(str(path), os.O_WRONLY | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        fh.write(value + "\n")
    return value


def _jwt_secret() -> str:
    """Resolve the local JWT secret lazily and keep it stable per workspace.

    Order: ``BIONODULO_JWT_SECRET``; else the workspace's file in the state
    directory. Older versions kept the secret at
    ``<workspace>/.bionodulo_jwt_secret``, where the workspace file API could
    read it, so that value is never adopted: the file is deleted and a fresh
    secret replaces it, which signs everyone out once. If the state directory
    is not writable the secret lives in memory only and tokens do not survive
    a restart.
    """
    global _JWT_SECRET_CACHE
    if _JWT_SECRET_CACHE:
        return _JWT_SECRET_CACHE

    env_secret = os.environ.get("BIONODULO_JWT_SECRET", "").strip()
    if env_secret:
        _JWT_SECRET_CACHE = env_secret
        return env_secret

    from bionodulo.core.workspace import resolve_workspace_root

    workspace_root = resolve_workspace_root()
    secret_path = _jwt_secret_path(workspace_root)
    legacy_path = workspace_root / _LEGACY_WORKSPACE_SECRET_NAME
    secret = _read_secret(secret_path)
    if not secret:
        secret = secrets.token_hex(32)
        try:
            secret = _write_secret(secret_path, secret)
            logger.info("Stored the workspace JWT secret at %s", secret_path)
        except OSError as exc:
            logger.warning(
                "BIONODULO_JWT_SECRET is not set and %s is not writable (%s). "
                "Collaboration tokens will not survive a server restart.",
                secret_path.parent,
                exc,
            )
    try:
        legacy_path.unlink()
    except FileNotFoundError:
        pass
    except OSError as exc:
        logger.warning("Could not remove the old workspace JWT secret %s: %s", legacy_path, exc)
    else:
        logger.info("Removed the old workspace JWT secret; collaboration sign-ins from before need repeating")

    _JWT_SECRET_CACHE = secret
    return secret


def _oidc_jwks_client() -> jwt.PyJWKClient | None:
    """Return a cached JWKS client for external OIDC providers."""
    global _OIDC_JWKS_CLIENT
    if not OIDC_ISSUER and not OIDC_JWKS_URL:
        return None
    if _OIDC_JWKS_CLIENT is None:
        jwks_url = OIDC_JWKS_URL or f"{OIDC_ISSUER}/.well-known/jwks.json"
        _OIDC_JWKS_CLIENT = jwt.PyJWKClient(jwks_url)
    return _OIDC_JWKS_CLIENT


def _validate_oidc_token(token: str) -> dict[str, Any] | None:
    """Validate a JWT from Keycloak, SuperTokens, Clerk, or another OIDC provider.

    Clerk setup (optional self-host sign-in):
      - ``BIONODULO_OIDC_ISSUER``   = ``https://clerk.<your-domain>`` — the Clerk
        Frontend API URL (also the ``iss`` claim of Clerk session tokens).
      - ``BIONODULO_OIDC_JWKS_URL`` = ``<issuer>/.well-known/jwks.json`` —
        optional; derived from the issuer above when left unset.
      - ``BIONODULO_OIDC_AUDIENCE`` = the token's ``aud`` claim. Clerk's default
        session token has NO ``aud``, so create a Clerk JWT template named
        ``bionodulo`` whose ``aud`` equals this value; the frontend requests that
        template (see web/src/hooks/cloud/useClerkAuth.ts). If you instead leave
        the audience at the default ``bionodulo:auth`` and do not use a template,
        validation will fail on the missing ``aud`` — so the JWT template is the
        supported path for Clerk.
    """
    client = _oidc_jwks_client()
    if client is None:
        return None
    try:
        signing_key = client.get_signing_key_from_jwt(token)
        payload = jwt.decode(
            token,
            signing_key.key,
            algorithms=["RS256", "RS384", "RS512", "ES256", "ES384", "ES512"],
            audience=OIDC_AUDIENCE,
            issuer=OIDC_ISSUER or None,
        )
        if not payload.get("sub"):
            return None
        payload.setdefault("role", "editor")
        payload.setdefault("name", payload.get("preferred_username") or payload.get("email") or payload["sub"])
        return payload
    except jwt.InvalidTokenError as exc:
        logger.debug("OIDC JWT validation failed: %s", exc)
    except Exception as exc:
        logger.debug("OIDC JWKS validation failed: %s", exc)
    return None


def _looks_like_local_token(token: str) -> bool:
    """Return True for BioNodulo-issued JWTs without verifying them."""
    try:
        header = jwt.get_unverified_header(token)
        payload = jwt.decode(
            token,
            options={
                "verify_signature": False,
                "verify_exp": False,
                "verify_aud": False,
            },
        )
    except jwt.InvalidTokenError:
        return False
    aud = payload.get("aud")
    audiences = aud if isinstance(aud, list) else [aud]
    return header.get("alg") == JWT_ALGORITHM and JWT_AUDIENCE in audiences


def create_token(
    user_id: str,
    name: str,
    role: str = "editor",
    expiry_hours: int = DEFAULT_EXPIRY_HOURS,
    scope: str | None = None,
) -> str:
    """Create a signed JWT for a user.

    Args:
        user_id: Opaque user identifier (persisted in ``sub`` claim).
        name: Human-readable display name.
        role: Permission role — ``owner`` | ``editor`` | ``viewer`` | ``commenter``.
        expiry_hours: Token lifetime in hours.
        scope: Optional ``scope`` claim that narrows what the token may do.

    Returns:
        A compact-serialised JWT string.
    """
    now = int(time.time())
    payload: dict[str, Any] = {
        "sub": user_id,
        "name": name,
        "role": role,
        "iat": now,
        "aud": JWT_AUDIENCE,
    }
    if scope:
        payload["scope"] = scope
    return generate_jwt(
        payload,
        _jwt_secret(),
        lifetime_seconds=expiry_hours * 3600,
        algorithm=JWT_ALGORITHM,
    )


def validate_token(token: str) -> dict[str, Any] | None:
    """Validate a JWT and return its payload, or ``None`` if invalid.

    Args:
        token: The compact-serialised JWT string.

    Returns:
        The decoded payload dict, or ``None`` if the token is expired,
        malformed, or has an invalid signature.
    """
    try:
        payload = decode_jwt(
            token,
            _jwt_secret(),
            audience=[JWT_AUDIENCE],
            algorithms=[JWT_ALGORITHM],
        )
        if not payload.get("sub"):
            return None
        return payload
    except jwt.ExpiredSignatureError:
        logger.debug("JWT validation failed: expired signature")
        return None
    except jwt.InvalidTokenError as exc:
        logger.debug("JWT validation failed: %s", exc)
        if _looks_like_local_token(token):
            return None
        return _validate_oidc_token(token)


def generate_user_id() -> str:
    """Generate a unique user identifier.

    Returns:
        A v4 UUID without dashes, prefixed with ``u_``.
    """
    return f"u_{uuid.uuid4().hex}"


def get_token_from_header_or_query(request) -> str | None:
    """Extract a JWT token from request headers or query parameters.

    Checks the ``Authorization: Bearer <token>`` header first, then
    falls back to the ``?token=<jwt>`` query parameter.

    Args:
        request: A FastAPI/starlette Request object.

    Returns:
        The raw JWT string, or ``None`` if no token was found.
    """
    # 1. Check Authorization header
    auth_header = request.headers.get("Authorization", "")
    if auth_header.startswith("Bearer "):
        token = auth_header[7:].strip()
        if token:
            return token
    # 2. Check query parameter
    token = request.query_params.get("token", "")
    if token:
        return token
    return None


def get_auth_ws(query_params: dict[str, str]) -> dict[str, Any] | None:
    """Extract and validate a JWT from WebSocket query parameters.

    Expects ``?token=<jwt>`` in the connection URL.

    Args:
        query_params: Parsed query-string parameters (key -> value).

    Returns:
        The decoded token payload, or ``None`` if no token was provided
        or the token is invalid.
    """
    token = query_params.get("token", "")
    if not token:
        logger.debug("No token in WebSocket query params")
        return None
    payload = validate_token(token)
    if payload is None:
        logger.debug("WebSocket token validation failed")
    return payload
