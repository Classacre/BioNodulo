"""Generic HTTP request node for arbitrary REST APIs."""
from __future__ import annotations

import base64
import json
import re
from collections import OrderedDict
from collections.abc import Collection
from pathlib import Path
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

import httpx

from bionodulo.core.credentials import (
    CREDENTIAL_REFERENCE_PREFIX,
    credential_reference_key,
    is_secret_key,
    resolve_secret_value,
)
from bionodulo.core.key_addresses import needs_own_key
from bionodulo.nodes.base import BaseNode
from bionodulo.nodes.builtin.api.http import APICache, APIHttpClient, TokenBucketRateLimiter


HTTP_USER_AGENT = "BioNodulo/2.0 (workflow node; generic HTTP)"
MAX_RETRIES = 3
RETRY_DELAY_S = 1.0
REQUEST_TIMEOUT_S = 30.0
MAX_TIMEOUT_S = 300.0
MAX_CACHE_TTL_S = 86400.0
MAX_RATE_LIMIT_PER_SECOND = 1000.0
MAX_RESPONSE_BYTES = 64 * 1024 * 1024
HTTP_METHODS = ("GET", "POST", "PUT", "PATCH", "DELETE", "HEAD")
SENSITIVE_RESPONSE_HEADERS = {
    "authorization",
    "proxy-authenticate",
    "set-cookie",
    "www-authenticate",
}
SENSITIVE_QUERY_KEYS = {
    "api_key",
    "apikey",
    "auth",
    "authorization",
    "key",
    "passwd",
    "password",
    "secret",
    "sig",
    "signature",
    "token",
}
HTTP_API_CACHE = APICache.from_environment(default_ttl_seconds=300.0)
# Where credential://name is a part of a longer value ("Bearer credential://name") the name ends at the next blank.
_REFERENCE_IN_TEXT_RE = re.compile(re.escape(CREDENTIAL_REFERENCE_PREFIX) + r"([^\s,;]+)", re.IGNORECASE)
# One limiter for a host and a rate, so that all steps that call the host share it.
# The one used longest ago is dropped when there are too many: a loop over a list
# of addresses would otherwise keep one for every host the engine ever called.
MAX_HTTP_RATE_LIMITERS = 1024
HTTP_RATE_LIMITERS: OrderedDict[tuple[str, float], TokenBucketRateLimiter] = OrderedDict()


def _node_output_dir(node: BaseNode, context: Any) -> Path:
    base = Path(getattr(context, "node_dir", ".") if context else ".")
    out_dir = base / node.NODE_ID
    out_dir.mkdir(parents=True, exist_ok=True)
    return out_dir


def _safe_filename(value: str) -> str:
    name = re.sub(r"[^A-Za-z0-9._-]+", "_", value).strip("._")
    return name or "response"


def _parse_mapping(value: Any, field_name: str) -> dict[str, Any]:
    if value in (None, ""):
        return {}
    if isinstance(value, dict):
        return dict(value)
    try:
        parsed = json.loads(str(value))
    except json.JSONDecodeError as exc:
        raise ValueError(f"{field_name} must be a JSON object") from exc
    if not isinstance(parsed, dict):
        raise ValueError(f"{field_name} must be a JSON object")
    return parsed


def _string_headers(value: dict[str, Any]) -> dict[str, str]:
    return {str(key): str(header_value) for key, header_value in value.items()}


def _holds_reference(value: Any) -> bool:
    return CREDENTIAL_REFERENCE_PREFIX in str(value).lower()


def _stored_key(name: str, field_name: str, context: Any) -> str:
    key = resolve_secret_value(f"{CREDENTIAL_REFERENCE_PREFIX}{name}", context)
    if not key:
        raise ValueError(f"{field_name}: no key is stored under the name {name!r}. Add it to api_secrets in the settings.")
    return key


def _with_stored_keys(value: Any, field_name: str, context: Any) -> Any:
    """*value* with the stored key in the place of each ``credential://name``; any other value as it is."""
    if not _holds_reference(value):
        return value
    if isinstance(value, list):
        return [_with_stored_keys(item, field_name, context) for item in value]
    name = credential_reference_key(value)
    if name and not _holds_reference(name):
        return _stored_key(name, field_name, context)
    return _REFERENCE_IN_TEXT_RE.sub(lambda found: _stored_key(found.group(1), field_name, context), str(value))


def _url_with_stored_keys(url: str, context: Any) -> tuple[str, set[str]]:
    """*url* with the stored keys its query refers to, and the names of the parameters that hold one."""
    parts = urlsplit(url)
    pairs = parse_qsl(parts.query, keep_blank_values=True)
    names = {name for name, value in pairs if _holds_reference(value)}
    if not names:
        return url, names
    query = urlencode([(name, _with_stored_keys(value, "url", context)) for name, value in pairs])
    return urlunsplit((parts.scheme, parts.netloc, parts.path, query, parts.fragment)), names


def _redact_response_headers(value: Any) -> dict[str, str]:
    headers = dict(value)
    return {
        str(key): "[REDACTED]" if str(key).lower() in SENSITIVE_RESPONSE_HEADERS else str(item)
        for key, item in headers.items()
    }


def _sensitive_query_key(value: str) -> bool:
    key = value.strip().lower().replace("-", "_")
    return key in SENSITIVE_QUERY_KEYS or any(
        marker in key for marker in ("credential", "password", "secret", "signature", "token")
    )


def _redact_url(value: Any, keys: Collection[str] = ()) -> str:
    """*value* without its password and the keys in its query: those a name gives away, and the parameters in *keys*."""
    parsed = urlsplit(str(value))
    hostname = parsed.hostname or ""
    rendered_host = f"[{hostname}]" if ":" in hostname and not hostname.startswith("[") else hostname
    if parsed.port is not None:
        rendered_host = f"{rendered_host}:{parsed.port}"
    netloc = f"[REDACTED]@{rendered_host}" if parsed.username is not None else rendered_host
    query = urlencode(
        [
            (key, "[REDACTED]" if key in keys or _sensitive_query_key(key) else item)
            for key, item in parse_qsl(parsed.query, keep_blank_values=True)
        ],
        doseq=True,
    )
    return urlunsplit((parsed.scheme, netloc, parsed.path, query, parsed.fragment))


def _parse_bool(value: Any, field_name: str) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, int) and value in {0, 1}:
        return bool(value)
    text = str(value).strip().lower()
    if text in {"1", "true", "yes", "on"}:
        return True
    if text in {"0", "false", "no", "off"}:
        return False
    raise ValueError(f"{field_name} must be a boolean")


def _auth_headers(kwargs: dict[str, Any], url: str, context: Any) -> dict[str, str]:
    mode = str(kwargs.get("auth_mode", "none") or "none").lower()
    if mode == "bearer":
        # The step names the address, so a stored key goes there only when the step names the key as well.
        token = resolve_secret_value(kwargs.get("bearer_token", ""), context)
        if not token:
            raise ValueError(f"auth_mode=bearer requires a bearer token credential. {needs_own_key(url, typed='bearer_token')}")
        return {"Authorization": f"Bearer {token}"}
    if mode == "basic":
        username = str(kwargs.get("username", "") or "")
        password = resolve_secret_value(kwargs.get("password", ""), context)
        if not username:
            raise ValueError("auth_mode=basic requires both username and password")
        if not password:
            raise ValueError(
                f"auth_mode=basic requires both username and password. {needs_own_key(url, typed='password')}"
            )
        encoded = base64.b64encode(f"{username}:{password}".encode("utf-8")).decode("ascii")
        return {"Authorization": f"Basic {encoded}"}
    return {}


def _request_body(body_format: str, body: Any) -> tuple[Any | None, Any | None]:
    mode = str(body_format or "none").lower()
    if mode not in {"none", "json", "form", "text"}:
        raise ValueError(f"Unsupported body_format: {body_format}")
    if mode == "none" or body in (None, ""):
        return None, None
    if mode == "json":
        try:
            return json.loads(str(body)), None
        except json.JSONDecodeError as exc:
            raise ValueError("body must be valid JSON when body_format=json") from exc
    if mode == "form":
        return None, _parse_mapping(body, "body")
    if mode == "text":
        return None, str(body)
    raise AssertionError(f"Unhandled body_format: {body_format}")


def _rate_limiter(url: str, rate_per_second: float) -> TokenBucketRateLimiter:
    key = (urlsplit(url).netloc.rpartition("@")[2].lower(), float(rate_per_second))
    limiter = HTTP_RATE_LIMITERS.get(key)
    if limiter is None:
        while len(HTTP_RATE_LIMITERS) >= MAX_HTTP_RATE_LIMITERS:
            HTTP_RATE_LIMITERS.popitem(last=False)
        limiter = HTTP_RATE_LIMITERS[key] = TokenBucketRateLimiter(rate_per_second=rate_per_second, burst=1)
    HTTP_RATE_LIMITERS.move_to_end(key)
    return limiter


async def _request(
    *,
    method: str,
    url: str,
    params: dict[str, Any],
    headers: dict[str, str],
    json_body: Any | None,
    data: Any | None,
    timeout: float,
    follow_redirects: bool,
    retries: int = MAX_RETRIES,
    retry_delay: float = RETRY_DELAY_S,
    cache_ttl: float | None = None,
    rate_limit_per_second: float | None = None,
    key_headers: Collection[str] = (),
) -> httpx.Response:
    cache = HTTP_API_CACHE if cache_ttl and cache_ttl > 0 else None
    rate_limiter = (
        _rate_limiter(url, rate_limit_per_second)
        if rate_limit_per_second and rate_limit_per_second > 0
        else None
    )
    client = APIHttpClient(cache=cache, rate_limiter=rate_limiter, key_headers=key_headers)
    try:
        return await client.request(
            method,
            url,
            params=params,
            headers=headers,
            json=json_body,
            data=data,
            timeout=timeout,
            follow_redirects=follow_redirects,
            retries=retries,
            retry_delay=retry_delay,
            cache_ttl=cache_ttl,
        )
    except httpx.HTTPStatusError as exc:
        status = exc.response.status_code
        body = exc.response.text[:500]
        raise RuntimeError(f"HTTP Request failed with HTTP {status}: {body}") from exc
    except httpx.HTTPError as exc:
        raise RuntimeError(f"HTTP Request failed: {exc}") from exc


class HTTPRequestNode(BaseNode):
    """Make a generic HTTP request and write the response body to disk."""

    NODE_ID = "http_request"
    ONLINE_SERVICE = "the address in its settings"
    DISPLAY_NAME = "HTTP Request"
    CATEGORY = "api"
    DESCRIPTION = (
        "Call any HTTP or REST API with query parameters, headers, auth, and JSON/text/form bodies. "
        "A failed request is tried up to three times, except POST and PATCH, which are sent once."
    )
    CACHE_VERSION = "1.0.0-urlquery"
    SEARCH_ALIASES = ["http", "request", "rest", "api", "web", "fetch", "url", "json"]
    RETURN_TYPES = ("FILE", "JSON")
    RETURN_NAMES = ("response_body", "metadata")
    REQUIRES_EXTERNAL_TOOLS = False
    # The server may answer something else, or is to do something, each time. Within cache_ttl the
    # answer of an earlier run is taken from HTTP_API_CACHE.
    EXECUTOR_CACHE_POLICY = "always_run"
    EXPERIMENTAL = True
    VERSION = "1.0.0"
    GIT_URL = "https://github.com/encode/httpx.git"
    GIT_COMMIT = "26d48e0634e6ee9cdc0533996db289ce4b430177"
    LIBRARY_VERSION = "httpx 0.28.1"
    PRODUCT_SOURCE_COMMIT = "4382f1f4b19a9202dbd3cca0d25c300b9e1e2af6"
    DOCUMENTATION_URL = "https://developer.mozilla.org/en-US/docs/Web/HTTP"

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, dict[str, Any]]:
        return {
            "required": {
                "url": ("STRING", {"default": "", "description": "HTTP or HTTPS URL"}),
                "method": (list(HTTP_METHODS), {"default": "GET"}),
            },
            "optional": {
                "query_params": ("STRING", {"default": "{}", "multiline": True, "description": "JSON object of query parameters, added to those in the URL; the same name replaces the one in the URL. credential://name stands for a stored key"}),
                "headers": ("STRING", {"default": "{}", "multiline": True, "description": "JSON object of request headers. credential://name stands for a stored key"}),
                "body_format": ("STRING", {"default": "none", "options": ["none", "json", "text", "form"]}),
                "body": (
                    "STRING",
                    {
                        "default": "",
                        "multiline": True,
                        "displayOptions": {"show": {"body_format": ["json", "text", "form"]}},
                    },
                ),
                "auth_mode": ("STRING", {"default": "none", "options": ["none", "bearer", "basic"]}),
                "bearer_token": (
                    "STRING",
                    {
                        "default": "",
                        "advanced": True,
                        "displayOptions": {"show": {"auth_mode": ["bearer"]}},
                    },
                ),
                "username": (
                    "STRING",
                    {
                        "default": "",
                        "advanced": True,
                        "displayOptions": {"show": {"auth_mode": ["basic"]}},
                    },
                ),
                "password": (
                    "STRING",
                    {
                        "default": "",
                        "advanced": True,
                        "displayOptions": {"show": {"auth_mode": ["basic"]}},
                    },
                ),
                "timeout": ("FLOAT", {"default": REQUEST_TIMEOUT_S, "min": 1, "max": MAX_TIMEOUT_S}),
                "follow_redirects": ("BOOLEAN", {"default": True}),
                "cache_ttl": ("FLOAT", {"default": 0, "min": 0, "max": MAX_CACHE_TTL_S, "description": "Use the answer to the same GET or HEAD request again for this many seconds; with 0 every run asks the server"}),
                "rate_limit_per_second": ("FLOAT", {"default": 0, "min": 0, "max": MAX_RATE_LIMIT_PER_SECOND, "description": "Maximum requests per second to this host, shared by all steps with the same limit; 0 disables rate limiting"}),
                "output_name": ("STRING", {"default": "", "description": "Optional response filename stem"}),
            },
            "hidden": {},
        }

    @classmethod
    def IS_CHANGED(cls, inputs: dict[str, Any]) -> Any:
        """Tell a request with a stored key in its headers or query from an older one that sent ``credential://name`` itself."""
        fields = (inputs.get(name) for name in ("url", "query_params", "headers"))
        return "stored-keys-put-in" if any(map(_holds_reference, fields)) else None

    @classmethod
    def VALIDATE_INPUTS(cls, inputs: dict[str, Any]) -> bool | str:
        url = str(inputs.get("url", "") or "").strip()
        if not url.startswith(("http://", "https://")):
            return "HTTP Request requires an http:// or https:// URL"
        method = str(inputs.get("method", "GET") or "GET").upper()
        if method not in HTTP_METHODS:
            return f"Unsupported HTTP method: {method}"
        auth_mode = str(inputs.get("auth_mode", "none") or "none").lower()
        if auth_mode not in {"none", "bearer", "basic"}:
            return f"Unsupported auth_mode: {auth_mode}"
        try:
            _parse_mapping(inputs.get("query_params", "{}"), "query_params")
            _parse_mapping(inputs.get("headers", "{}"), "headers")
            _request_body(str(inputs.get("body_format", "none")), inputs.get("body", ""))
            _parse_bool(inputs.get("follow_redirects", True), "follow_redirects")
        except ValueError as exc:
            return str(exc)
        for field, default, minimum, maximum in (
            ("timeout", REQUEST_TIMEOUT_S, 1.0, MAX_TIMEOUT_S),
            ("cache_ttl", 0.0, 0.0, MAX_CACHE_TTL_S),
            ("rate_limit_per_second", 0.0, 0.0, MAX_RATE_LIMIT_PER_SECOND),
        ):
            raw_value = inputs.get(field, default)
            if raw_value is None or str(raw_value).strip() == "":
                raw_value = default
            try:
                value = float(raw_value)
            except (TypeError, ValueError):
                return f"{field} must be a number"
            if value < minimum or value > maximum:
                return f"{field} must be between {minimum:g} and {maximum:g}"
        return True

    async def run(self, **kwargs: Any) -> dict[str, Any]:
        context = kwargs.pop("context", None)
        validation = self.__class__.VALIDATE_INPUTS(kwargs)
        if validation is not True:
            raise ValueError(f"Input validation failed: {validation}")
        url = str(kwargs.get("url", "") or "").strip()
        from bionodulo.core.netguard import assert_safe_url_async

        # SSRF guard: block loopback/link-local/private hosts. The name lookup is
        # the loop's own, because this run() is awaited on the engine's loop.
        await assert_safe_url_async(url)
        method = str(kwargs.get("method", "GET") or "GET").upper()

        params = _parse_mapping(kwargs.get("query_params", "{}"), "query_params")
        typed_headers = _parse_mapping(kwargs.get("headers", "{}"), "headers")
        url, key_parameters = _url_with_stored_keys(url, context)
        key_parameters |= {name for name, value in params.items() if _holds_reference(value)}
        key_headers = {str(name) for name, value in typed_headers.items() if _holds_reference(value) or is_secret_key(name)}
        params = {name: _with_stored_keys(value, "query_params", context) for name, value in params.items()}
        typed_headers = {name: _with_stored_keys(value, "headers", context) for name, value in typed_headers.items()}
        if params and urlsplit(url).query:
            url = str(httpx.URL(url).copy_merge_params(params))
            params = {}
        headers = {
            "User-Agent": HTTP_USER_AGENT,
            **_string_headers(typed_headers),
        }
        headers.update(_auth_headers(kwargs, url, context))
        json_body, data = _request_body(str(kwargs.get("body_format", "none")), kwargs.get("body", ""))
        timeout_value = kwargs.get("timeout", REQUEST_TIMEOUT_S)
        timeout = float(REQUEST_TIMEOUT_S if timeout_value in (None, "") else timeout_value)
        follow_redirects = _parse_bool(kwargs.get("follow_redirects", True), "follow_redirects")
        cache_value = kwargs.get("cache_ttl", 0)
        rate_value = kwargs.get("rate_limit_per_second", 0)
        cache_ttl = float(0 if cache_value in (None, "") else cache_value)
        rate_limit_per_second = float(0 if rate_value in (None, "") else rate_value)

        request_options: dict[str, Any] = {}
        if method in {"POST", "PATCH"}:
            # A second try could carry out the same change twice.
            request_options["retries"] = 1
        if cache_ttl > 0:
            request_options["cache_ttl"] = cache_ttl
        if rate_limit_per_second > 0:
            request_options["rate_limit_per_second"] = rate_limit_per_second
        if key_headers:
            request_options["key_headers"] = sorted(key_headers)

        response = await _request(
            method=method,
            url=url,
            params=params,
            headers=headers,
            json_body=json_body,
            data=data,
            timeout=timeout,
            follow_redirects=follow_redirects,
            **request_options,
        )

        content_type = str(response.headers.get("content-type", "")).split(";", 1)[0].strip().lower()
        if "json" in content_type:
            extension = ".json"
        elif content_type.startswith("text/") or not content_type:
            extension = ".txt"
        else:
            extension = ".bin"
        output_name = str(kwargs.get("output_name", "") or "").strip()
        filename = _safe_filename(output_name or "response") + extension
        body_path = _node_output_dir(self, context) / filename
        content = getattr(response, "content", None)
        if isinstance(content, bytes):
            if len(content) > MAX_RESPONSE_BYTES:
                raise RuntimeError(f"HTTP response exceeds the {MAX_RESPONSE_BYTES}-byte node limit")
            body_path.write_bytes(content)
        else:
            text = str(response.text)
            if len(text.encode("utf-8")) > MAX_RESPONSE_BYTES:
                raise RuntimeError(f"HTTP response exceeds the {MAX_RESPONSE_BYTES}-byte node limit")
            body_path.write_text(text, encoding="utf-8")

        metadata: dict[str, Any] = {
            "status_code": response.status_code,
            "url": _redact_url(response.url, key_parameters),
            "content_type": content_type,
            "headers": _redact_response_headers(response.headers),
            "response_body": str(body_path),
        }
        if "json" in content_type:
            try:
                if hasattr(response, "json"):
                    metadata["json"] = response.json()
                else:
                    metadata["json"] = json.loads(response.text)
            except (TypeError, ValueError):
                pass

        return {
            "outputs": {
                "response_body": str(body_path),
                "metadata": metadata,
            }
        }
