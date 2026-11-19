"""Hosted failures must not invent a quota window or leak provider details."""
from __future__ import annotations

from bionodulo.ai.hosted import friendly_hosted_error


def test_generic_429_is_temporary_not_daily_exhaustion() -> None:
    message = friendly_hosted_error(RuntimeError("429 upstream provider rate limit: secret-model"))
    assert "temporarily rate-limited" in message
    assert "today" not in message.lower()
    assert "00:00 UTC" not in message
    assert "secret-model" not in message


def test_legacy_quota_type_without_reset_does_not_invent_one() -> None:
    message = friendly_hosted_error(RuntimeError('{"type":"global_quota_exhausted"}'))
    assert "temporarily rate-limited" in message
    assert "00:00 UTC" not in message
    assert "today" not in message.lower()


def test_explicit_valid_future_reset_may_be_shown() -> None:
    message = friendly_hosted_error(RuntimeError(
        '{"type":"global_quota_exhausted","reset_at":"2099-01-01T12:00:00Z"}'
    ))
    assert "2099-01-01T12:00:00Z" in message
    assert "today" not in message.lower()


def test_malformed_reset_is_ignored() -> None:
    message = friendly_hosted_error(RuntimeError(
        '{"type":"global_quota_exhausted","reset_at":"2099-99-99T12:00:00Z"}'
    ))
    assert "2099-99-99" not in message


def test_site_rate_limit_payload_shows_its_reset_time() -> None:
    # The body the website's AI proxy answers a rate limit with.
    payload = (
        '429 {"error": {"message": "The hosted AI services are currently rate-limited. '
        'A provider reported a reset at 2099-03-04T05:06:07.000Z. You can also add your own provider '
        'API key in the app\'s Settings.", "type": "hosted_rate_limited", '
        '"reset_at": "2099-03-04T05:06:07.000Z"}}'
    )
    message = friendly_hosted_error(RuntimeError(payload))
    assert "temporarily rate-limited" in message
    assert "reset at 2099-03-04T05:06:07.000Z" in message


def test_site_rate_limit_payload_without_reset_says_try_again() -> None:
    payload = (
        '429 {"error": {"message": "The hosted AI services are currently rate-limited. '
        'Please retry in a few minutes. You can also add your own provider API key in the app\'s Settings.", '
        '"type": "hosted_rate_limited", "reset_at": null}}'
    )
    message = friendly_hosted_error(RuntimeError(payload))
    assert "temporarily rate-limited" in message
    assert "try again shortly" in message
    assert "reset at" not in message


def test_past_reset_time_is_not_shown() -> None:
    message = friendly_hosted_error(RuntimeError(
        '{"error": {"type": "hosted_rate_limited", "reset_at": "2001-01-01T00:00:00Z"}}'
    ))
    assert "2001-01-01" not in message
