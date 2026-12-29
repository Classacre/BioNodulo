"""Environment-based configuration for the BioNodulo MCP server."""

from __future__ import annotations

import json
import os
import sys
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit

import httpx

# The desktop shell's Tauri identifier: its data folder is named after it.
DESKTOP_APP_ID = "com.bionodulo.desktop"
DISCOVERY_FILE_NAME = "backend.json"
DISCOVERY_SCHEMA = 1
# A backend started by hand for development (python main.py --dev --port 8765).
DEVELOPMENT_DESKTOP_URL = "http://127.0.0.1:8765"
DISCOVERY_PROBE_SECONDS = 1.5

_LOOPBACK_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})
_FALSE_WORDS = frozenset({"0", "false", "no", "off"})


def env_flag(name: str, default: bool) -> bool:
    """A boolean environment variable; unset or empty means ``default``, case is ignored."""
    value = os.environ.get(name, "").strip().lower()
    if not value:
        return default
    return value not in _FALSE_WORDS


def is_loopback_url(url: str) -> bool:
    """An http URL of this computer with nothing but a scheme, host and port."""
    try:
        parsed = urlsplit(url)
        parsed.port  # noqa: B018 - raises ValueError for a malformed port
    except ValueError:
        return False
    return (parsed.scheme == "http" and parsed.hostname in _LOOPBACK_HOSTS
            and not parsed.username and not parsed.password and parsed.path in {"", "/"}
            and not parsed.query and not parsed.fragment)


def discovery_file() -> Path | None:
    """Where a running BioNodulo desktop app announces its backend.

    The shell writes ``backend.json`` into its data folder (Tauri's
    app_data_dir) once the backend answers and removes it when the backend
    stops. BIONODULO_DESKTOP_DISCOVERY_FILE names another file.
    """
    override = os.environ.get("BIONODULO_DESKTOP_DISCOVERY_FILE")
    if override:
        return Path(override)
    if sys.platform == "win32":
        appdata = os.environ.get("APPDATA")
        if not appdata:
            return None
        base = Path(appdata)
    elif sys.platform == "darwin":
        base = Path.home() / "Library" / "Application Support"
    else:
        base = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share")
    return base / DESKTOP_APP_ID / DISCOVERY_FILE_NAME


def _announced_url(text: str) -> str | None:
    try:
        record = json.loads(text)
    except ValueError:
        return None
    if not isinstance(record, dict):
        return None
    schema = record.get("schema")
    # JSON's true equals 1 in Python and is no version.
    if isinstance(schema, bool) or not isinstance(schema, int) or schema != DISCOVERY_SCHEMA:
        return None
    url = record.get("url")
    if not isinstance(url, str) or not is_loopback_url(url):
        return None
    return url.rstrip("/")


class DesktopLocator:
    """Finds the local BioNodulo backend the desktop tools talk to.

    In order: BIONODULO_DESKTOP_URL; the desktop app's discovery file, when it
    names a loopback URL whose /api/health answers; the development default.
    A file left behind by a shell that was killed names a backend that is
    gone, so the file is never trusted without that answer. A file that
    passed is not asked again until its content changes.
    """

    def __init__(self) -> None:
        self._accepted: tuple[str, str] | None = None

    async def url(self) -> tuple[str, str]:
        """The backend URL and how it was found: ``environment``, ``discovery`` or ``development``."""
        explicit = os.environ.get("BIONODULO_DESKTOP_URL")
        if explicit:
            return explicit, "environment"
        found = await self._discovered()
        if found:
            return found, "discovery"
        return DEVELOPMENT_DESKTOP_URL, "development"

    async def _discovered(self) -> str | None:
        path = discovery_file()
        if path is None:
            return None
        try:
            text = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            return None
        if self._accepted and self._accepted[0] == text:
            return self._accepted[1]
        url = _announced_url(text)
        if url is None or not await _answers_health(url):
            return None
        self._accepted = (text, url)
        return url


async def _answers_health(url: str) -> bool:
    try:
        async with httpx.AsyncClient(timeout=DISCOVERY_PROBE_SECONDS, trust_env=False) as client:
            response = await client.get(f"{url}/api/health")
    except httpx.HTTPError:
        return False
    return response.status_code == 200


@dataclass(frozen=True)
class Settings:
    # Cloud API
    api_url: str = os.environ.get("BIONODULO_API_URL", "https://bionodulo.com")
    team_id: str | None = os.environ.get("BIONODULO_TEAM_ID") or None

    # Auth: either a static token, or Clerk backend credentials for auto-refresh
    auth_token: str | None = os.environ.get("BIONODULO_AUTH_TOKEN") or None
    clerk_secret_key: str | None = os.environ.get("CLERK_SECRET_KEY") or None
    clerk_user_id: str | None = os.environ.get("BIONODULO_USER_ID") or None
    clerk_user_email: str | None = os.environ.get("BIONODULO_USER_EMAIL") or None

    # Local desktop app (optional; unauthenticated local FastAPI backend). Its
    # address is looked up on every use (DesktopLocator): the app may start,
    # stop or move to another port while this server runs.
    desktop_enabled: bool = env_flag("BIONODULO_DESKTOP", True)


def load_settings() -> Settings:
    return Settings()
