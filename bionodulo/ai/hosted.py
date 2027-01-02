"""Hosted assistant: run the AI through BioNodulo's cloud, not a user's own key.

*We* hold the upstream credential, so the desktop app must never see it: the
key and the provider's hostnames live only in the cloud, behind an
authenticated proxy that speaks the ordinary OpenAI Chat Completions wire
format. The website decides by the plan of the person's team who answers:

- on the free plan free services of third parties, at no cost. Which one it
  was is not told. The proxy limits how many requests a person sends in a
  minute; there is no daily quota to use up;
- on a paid plan private AI: models of several makers, run where nothing is
  stored and paid with the team's credits. The website names them to the editor
  (`Credits.assistant` of the contract), a request may ask for one by its id,
  and what goes wrong is told in words of the website's own.

So the local backend calls the cloud proxy and authenticates as the signed-in
user, borrowing the bearer token the editor already sends with every local
request. The token never leaves the machine except to our own API.

Users who prefer their own key still can: configuring `bionodulo.llm.apiKey`
selects a provider directly (GPT, Claude, or any LiteLLM-supported provider)
and bypasses all of this. Their own key always wins.
"""

from __future__ import annotations

import os
import re
from datetime import datetime, timezone

from bionodulo.core.config import editor_mode_from_env, website_address

# Default cloud host. Overridable for staging and for self-hosted deployments,
# but never pointing at the upstream provider -- that indirection is the point.
DEFAULT_CLOUD_API = "https://cloud.bionodulo.com"

#: Wire format the proxy exposes.
#:
#: The OpenAI format, deliberately: it honours our system prompts exactly and
#: is the only format the proxy serves. LiteLLM's openai provider appends
#: `/chat/completions` to the base, so the proxy path ends at `/v1`.
HOSTED_PROVIDER = "openai"

#: The model of a request that names none: the website decides who answers.
#: A person of a paid team may name one of its private models instead
#: (`assistant_model` of a chat request).
HOSTED_MODEL = "bionodulo-ai"

#: How the id of every private model begins.
PRIVATE_MODEL_PREFIX = "bionodulo-private-"


def is_private_model(model: str | None) -> bool:
    """Whether a request asks for private AI by name."""
    return (model or "").startswith(PRIVATE_MODEL_PREFIX)


def may_be_private(model: str | None) -> bool:
    """Whether private AI may answer a request: asked for by name, or by the decision of the website."""
    return model == HOSTED_MODEL or is_private_model(model)


PROXY_PATH = "/api/ai/proxy/v1"
#: Only private AI answers here. A website from before private AI does not know
#: this address and sends nothing on; at the other one it would have a free
#: service answer, whatever model the request names.
PRIVATE_PROXY_PATH = "/api/ai/proxy/private/v1"


def _named_website() -> str:
    """``BIONODULO_ACCOUNT_URL`` as it was given; the shared editor does not read it."""
    return "" if editor_mode_from_env() else os.environ.get("BIONODULO_ACCOUNT_URL", "").strip()


def cloud_api_base() -> str:
    """Root of the BioNodulo cloud API, without a trailing slash.

    ``BIONODULO_CLOUD_API_URL``, else the website the operator named for cloud
    accounts: the token sent there is one of its accounts.
    """
    configured = os.environ.get("BIONODULO_CLOUD_API_URL", "").strip()
    return (configured or website_address(_named_website()) or DEFAULT_CLOUD_API).rstrip("/")


def hosted_api_base(model: str | None = None) -> str:
    """Base URL LiteLLM should target for the hosted assistant, when it is asked for this model."""
    return f"{cloud_api_base()}{PRIVATE_PROXY_PATH if is_private_model(model) else PROXY_PATH}"


def bearer_from_headers(headers: object) -> str | None:
    """Extract the caller's cloud token from an inbound request's headers.

    Accepts anything with a mapping-style ``get``, so both Starlette's
    ``Headers`` and a plain dict work.
    """
    getter = getattr(headers, "get", None)
    if getter is None:
        return None
    raw = getter("authorization") or getter("Authorization") or ""
    if not isinstance(raw, str):
        return None
    prefix = "bearer "
    if raw[: len(prefix)].lower() != prefix:
        return None
    token = raw[len(prefix) :].strip()
    return token or None


def is_hosted_enabled() -> bool:
    """Whether the hosted assistant may be used at all.

    Off switch for self-hosted deployments that want to force a user's own key
    rather than silently routing prompts through our cloud. Also off while
    ``BIONODULO_ACCOUNT_URL`` holds an address that is refused: a typing error
    must not send a test account's token to the real cloud.
    """
    named = _named_website()
    if named and website_address(named) is None and not os.environ.get("BIONODULO_CLOUD_API_URL", "").strip():
        return False
    return os.environ.get("BIONODULO_HOSTED_AI", "1").strip().lower() not in {
        "0",
        "false",
        "no",
    }


def hosted_unavailable_reason() -> str:
    """Why the assistant cannot run, phrased for the person reading it."""
    return (
        "To use the AI assistant, sign in to BioNodulo from the account menu: it "
        "then runs on our hosted model. Or add your own provider API key in "
        "Settings to use the assistant with a model of your choice."
    )


# Only an explicit reset field in a hosted quota error may be shown to users.
_RESET_ISO_RE = re.compile(r"(?:reset_at|resets? at)[^0-9]{0,8}(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?Z)", re.I)


#: How the website begins every error of private AI. LiteLLM keeps nothing of an
#: error but its message, so this is what the app can know it by.
PRIVATE_AI_MARK = "Private AI: "
_PRIVATE_AI_MAX_CHARS = 500


def _private_ai_text(text: str) -> str | None:
    """What the website says of an error of private AI, without what LiteLLM put around it."""
    # The last one: for an error inside a stream LiteLLM repeats the message in "Original exception: ...".
    said = text.rpartition(PRIVATE_AI_MARK)[2].strip().splitlines() if PRIVATE_AI_MARK in text else []
    return f"{PRIVATE_AI_MARK}{said[0]}"[:_PRIVATE_AI_MAX_CHARS] if said else None


def _http_status(exc: BaseException | None) -> int | None:
    """The status LiteLLM keeps on its errors, which the assistant raises on as the cause of its own."""
    while exc is not None:
        status = getattr(exc, "status_code", None)
        if isinstance(status, int):
            return status
        exc = exc.__cause__
    return None


def friendly_hosted_error(exc: BaseException, model: str | None = None) -> str:
    """Translate a hosted-mode failure into a message safe to show a user.

    Raw LiteLLM and proxy error text is never passed through: it could name the
    upstream provider or model. The exception is a text of private AI, which
    the website wrote for the person. A 429 can mean a brief upstream rate
    limit, not exhaustion of a shared daily allowance.
    """
    text = str(exc)
    private = _private_ai_text(text)
    if private:
        return private
    if is_private_model(model) and _http_status(exc) == 404:
        # A website from before private AI: it does not know the address.
        return f"{PRIVATE_AI_MARK}the website cannot answer it at the moment. Nothing was sent to another service."
    lowered = text.lower()
    # The website's proxy answers a rate limit with error type
    # hosted_rate_limited and a reset_at that is null unless the upstream gave
    # one; global_quota_exhausted is the name older proxies used.
    names_reset = "hosted_rate_limited" in lowered or "global_quota_exhausted" in lowered
    if names_reset or "429" in lowered or "rate limit" in lowered:
        match = _RESET_ISO_RE.search(text) if names_reset else None
        reset = None
        if match:
            try:
                parsed = datetime.fromisoformat(match.group(1).replace("Z", "+00:00"))
                if parsed > datetime.now(timezone.utc):
                    reset = match.group(1)
            except ValueError:
                pass
        guidance = f" The service reports a reset at {reset}." if reset else " Please try again shortly."
        return ("The hosted AI assistant is temporarily rate-limited." + guidance
                + " You can also add your own provider API key in Settings → AI.")
    return (
        "The hosted AI assistant is temporarily unavailable. Please try again "
        "in a moment, or add your own provider API key in Settings → AI to "
        "use the assistant with your own model."
    )
