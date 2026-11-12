"""A failing start through ``uvicorn server:app`` names the real error.

``server.app`` is built on first access. uvicorn reads it with getattr and
reports any AttributeError as 'Attribute "app" not found in module "server"',
so an AttributeError raised while building the app would lose its message and
traceback.
"""

from __future__ import annotations

import pytest
import uvicorn


class _Broken:
    pass


def _create_app_with_a_missing_attribute() -> object:
    return _Broken().settings  # type: ignore[attr-defined]


@pytest.fixture
def failing_server(monkeypatch: pytest.MonkeyPatch):
    import server

    monkeypatch.delitem(vars(server), "app", raising=False)
    monkeypatch.setattr(server, "create_app", _create_app_with_a_missing_attribute)
    return server


def test_reading_server_app_raises_the_real_error_as_the_cause(failing_server) -> None:
    with pytest.raises(RuntimeError, match="create_app") as raised:
        getattr(failing_server, "app")

    assert isinstance(raised.value.__cause__, AttributeError)
    assert "settings" in str(raised.value.__cause__)
    assert raised.value.__cause__.__traceback__ is not None
    assert "app" not in vars(failing_server)


def test_uvicorn_reports_the_real_error_instead_of_a_missing_attribute(failing_server) -> None:
    config = uvicorn.Config("server:app", log_config=None, ws="none")

    with pytest.raises(RuntimeError) as raised:
        config.load()

    assert isinstance(raised.value.__cause__, AttributeError)


def test_other_attributes_are_still_missing(failing_server) -> None:
    with pytest.raises(AttributeError, match="no_such_thing"):
        getattr(failing_server, "no_such_thing")
