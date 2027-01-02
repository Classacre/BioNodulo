"""HTTP clients for the BioNodulo cloud API and the local desktop app.

Cloud API: https://bionodulo.com/api (a.k.a. cloud.bionodulo.com).
  - Auth: Clerk session JWT as ``Authorization: Bearer <token>``.
  - Team selection: ``X-Team-Id`` header (optional; defaults to the user's
    first team membership).
  - Responses follow the shared ``ApiResponse<T> = {success, data?, error?}``
    envelope (some endpoints return raw JSON).

Desktop app: the local BioNodulo backend, found by config.DesktopLocator.
  Unauthenticated by design in local mode.
"""

from __future__ import annotations

from typing import Any
from urllib.parse import urlsplit

import httpx

from .auth import USER_AGENT
from .config import is_loopback_url

_FOUND = 302


class ApiError(RuntimeError):
    """An API call failed; message is safe to surface to the model."""

    def __init__(self, message: str, status_code: int | None = None) -> None:
        super().__init__(message)
        self.status_code = status_code


class CloudClient:
    """Async client for the BioNodulo cloud (website) REST API."""

    def __init__(
        self,
        base_url: str,
        token_provider: Any,
        team_id: str | None = None,
        timeout: float = 60.0,
    ) -> None:
        self._base_url = base_url.rstrip("/")
        self._token_provider = token_provider
        self._team_id = team_id
        self._timeout = timeout

    async def request(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        json: Any = None,
        envelope: bool = False,
        timeout: float | None = None,
    ) -> Any:
        """The answer's ``data``, or with ``envelope`` the whole body (a listing's cursor sits beside its data).

        ``timeout``: seconds to wait for this one answer, where the client's own are too few.
        """
        resp = await self._send(method, path, params=params, json=json, timeout=timeout)
        return self._handle(resp, method, path, envelope=envelope)

    async def redirect_target(self, path: str, *, params: dict[str, Any] | None = None) -> str:
        """The Location a GET answers with (a short-lived link the route mints), not what it points to.

        A redirect of the API itself (bionodulo.com to www.bionodulo.com, http
        to https) is no such link.
        """
        resp = await self._send("GET", path, params=params)
        location = resp.headers.get("location")
        if resp.status_code == _FOUND and location and not self._is_api_address(location, path):
            return location
        self._handle(resp, "GET", path)
        raise ApiError(f"GET {path} returned no link.", status_code=resp.status_code)

    def _is_api_address(self, location: str, path: str) -> bool:
        """Whether an address is one of the API: its host, with or without "www.", or the route that was asked."""
        target, api = urlsplit(location), urlsplit(self._base_url)
        hosts = {address.netloc.lower().removeprefix("www.") for address in (target, api)}
        return not target.netloc or len(hosts) == 1 or target.path == path

    async def _send(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        json: Any = None,
        timeout: float | None = None,
    ) -> httpx.Response:
        headers = {
            "User-Agent": USER_AGENT,
        }
        if self._token_provider is not None:
            token = await self._token_provider.get_token()
            headers["Authorization"] = f"Bearer {token}"
        if self._team_id:
            headers["X-Team-Id"] = self._team_id
        try:
            async with httpx.AsyncClient(
                base_url=self._base_url, headers=headers, timeout=timeout or self._timeout
            ) as client:
                return await client.request(method, path, params=params, json=json)
        except httpx.RequestError as exc:
            raise ApiError(
                f"Cannot reach the BioNodulo cloud API ({type(exc).__name__})."
            ) from exc

    @staticmethod
    def _handle(resp: httpx.Response, method: str, path: str, *, envelope: bool = False) -> Any:
        try:
            body = resp.json()
        except ValueError:
            body = resp.text
        if resp.status_code >= 400:
            detail = ""
            if isinstance(body, dict):
                detail = str(body.get("error") or body.get("message") or body)[:500]
            else:
                detail = str(body)[:500]
            raise ApiError(
                f"{method} {path} failed with HTTP {resp.status_code}: {detail}",
                status_code=resp.status_code,
            )
        # Unwrap the standard ApiResponse envelope when present.
        if isinstance(body, dict) and "success" in body:
            if body.get("success") is False:
                raise ApiError(
                    f"{method} {path} returned an error: "
                    f"{str(body.get('error'))[:500]}",
                    status_code=resp.status_code,
                )
            return body if envelope else body.get("data", body)
        return body

    # Convenience wrappers
    async def get(self, path: str, **kwargs: Any) -> Any:
        return await self.request("GET", path, **kwargs)

    async def post(self, path: str, **kwargs: Any) -> Any:
        return await self.request("POST", path, **kwargs)

    async def put(self, path: str, **kwargs: Any) -> Any:
        return await self.request("PUT", path, **kwargs)

    async def delete(self, path: str, **kwargs: Any) -> Any:
        return await self.request("DELETE", path, **kwargs)


class DesktopClient:
    """Async client for a locally running BioNodulo desktop backend.

    One connection pool per client, without proxy settings from the
    environment: a loopback request must never go through a proxy.
    """

    def __init__(self, base_url: str, timeout: float = 30.0) -> None:
        if not is_loopback_url(base_url):
            raise ApiError("The desktop endpoint must be an HTTP loopback URL.")
        self.base_url = base_url.rstrip("/")
        self._timeout = timeout
        self._client: httpx.AsyncClient | None = None

    def _http(self) -> httpx.AsyncClient:
        if self._client is None:
            self._client = httpx.AsyncClient(
                base_url=self.base_url,
                headers={"User-Agent": USER_AGENT},
                timeout=self._timeout,
                trust_env=False,
            )
        return self._client

    async def request(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        json: Any = None,
    ) -> Any:
        http = self._http()
        try:
            resp = await http.request(method, path, params=params, json=json)
        except (httpx.HTTPError, RuntimeError) as exc:
            # A RuntimeError of a closed client: the desktop app moved and aclose() ran while this call was on its way.
            if isinstance(exc, RuntimeError) and not http.is_closed:
                raise
            raise ApiError(
                f"Cannot reach the local BioNodulo app at {self.base_url} ({type(exc).__name__}). "
                "Start BioNodulo Desktop, or run `python main.py --dev --port 8765`, "
                "or set BIONODULO_DESKTOP_URL."
            ) from exc
        return CloudClient._handle(resp, method, path)

    async def get(self, path: str, **kwargs: Any) -> Any:
        return await self.request("GET", path, **kwargs)

    async def post(self, path: str, **kwargs: Any) -> Any:
        return await self.request("POST", path, **kwargs)

    async def ping(self) -> bool:
        try:
            await self.get("/api/health")
            return True
        except ApiError:
            return False

    async def aclose(self) -> None:
        client, self._client = self._client, None
        if client is not None:
            await client.aclose()
