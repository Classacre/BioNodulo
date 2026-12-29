"""Keep credentials out of uvicorn's request lines.

uvicorn logs every request with its query string: HTTP requests through the
``uvicorn.access`` logger, WebSocket handshakes through ``uvicorn.error``
(``'127.0.0.1:5000 - "WebSocket /ws?token=<token>" [accepted]'``). The editor
authenticates its event socket with ``?token=``, and an OAuth callback carries
``?code=``, so those lines would put a signed-in user's credential into every
log the backend writes, including the desktop's backend.log that users attach
to bug reports. The filter masks the values; the parameter names stay.
"""

from __future__ import annotations

import logging
import re
from typing import Any

from bionodulo.core.credentials import REDACTED

_SECRET_QUERY_RE = re.compile(
    r"""([?&](?:token|access_token|refresh_token|id_token|code|sig|signature)=)[^&\s"'#<>]+""",
    re.IGNORECASE,
)

#: The loggers uvicorn writes request lines to.
REQUEST_LOGGERS = ("uvicorn.access", "uvicorn.error")


def mask_query_secrets(text: str) -> str:
    """``text`` with the value of every credential query parameter masked."""
    return _SECRET_QUERY_RE.sub(rf"\g<1>{REDACTED}", text)


def _mask(value: Any) -> Any:
    return mask_query_secrets(value) if isinstance(value, str) else value


class QuerySecretFilter(logging.Filter):
    """Mask credential query values in a record's message and arguments.

    uvicorn passes the path as an argument (its access formatter reads
    ``record.args`` directly), so the arguments are masked as well as the
    message template.
    """

    def filter(self, record: logging.LogRecord) -> bool:
        record.msg = _mask(record.msg)
        if isinstance(record.args, tuple):
            record.args = tuple(_mask(arg) for arg in record.args)
        elif isinstance(record.args, dict):
            record.args = {key: _mask(value) for key, value in record.args.items()}
        return True


_FILTER = QuerySecretFilter()


def install_request_log_masking() -> None:
    """Attach the filter to uvicorn's request loggers; calling it again adds nothing.

    A logger's filter runs before the record reaches any handler, including the
    handlers of the ``uvicorn`` logger the record propagates to.
    """
    for name in REQUEST_LOGGERS:
        logging.getLogger(name).addFilter(_FILTER)
