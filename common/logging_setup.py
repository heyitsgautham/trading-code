"""One logging setup for every live service.

`configure(service)` replaces each service's own `logging.basicConfig` call.
LOG_LEVEL picks the level (default INFO). LOG_FORMAT picks the shape:
`text` (default) for a terminal, `json` for one JSON object per line, which
docker-compose sets so container logs can be parsed.

Every record carries the service name and, while an HTTP request is being
handled, that request's id. `RequestContextMixin` binds the id for each
request on an `http.server` handler: it reuses a well-formed incoming
X-Request-ID header or makes a new one, and echoes it back on the response.
"""

import contextvars
import json
import logging
import os
import re
import sys
import uuid
from datetime import UTC, datetime

REQUEST_ID: contextvars.ContextVar[str | None] = contextvars.ContextVar("request_id", default=None)
_VALID_ID = re.compile(r"^[A-Za-z0-9._-]{1,64}$")
_HANDLER_NAME = "common.logging_setup"


class _ContextFilter(logging.Filter):
    def __init__(self, service: str) -> None:
        super().__init__()
        self.service = service

    def filter(self, record: logging.LogRecord) -> bool:
        record.service = self.service
        record.request_id = REQUEST_ID.get()
        return True


class JsonFormatter(logging.Formatter):
    """One JSON object per record: timestamp, level, logger, message, service,
    request_id when one is bound, and the traceback when there is one."""

    def format(self, record: logging.LogRecord) -> str:
        out = {
            "timestamp": datetime.fromtimestamp(record.created, UTC).isoformat(
                timespec="milliseconds"
            ),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
            "service": getattr(record, "service", None),
        }
        rid = getattr(record, "request_id", None)
        if rid:
            out["request_id"] = rid
        if record.exc_info:
            out["exc_info"] = self.formatException(record.exc_info)
        return json.dumps(out, ensure_ascii=False)


class _TextFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        line = super().format(record)
        rid = getattr(record, "request_id", None)
        return f"{line} [req {rid}]" if rid else line


def configure(service: str, stream=None) -> logging.Handler:
    """Install the service's root handler, replacing any earlier one from here.

    Returns the handler so callers and tests can inspect it.
    """
    root = logging.getLogger()
    for h in list(root.handlers):
        if h.get_name() == _HANDLER_NAME:
            root.removeHandler(h)
    handler = logging.StreamHandler(stream or sys.stderr)
    handler.set_name(_HANDLER_NAME)
    handler.addFilter(_ContextFilter(service))
    if os.environ.get("LOG_FORMAT", "text").lower() == "json":
        handler.setFormatter(JsonFormatter())
    else:
        handler.setFormatter(_TextFormatter("%(asctime)s %(levelname)s %(name)s %(message)s"))
    root.addHandler(handler)
    root.setLevel(os.environ.get("LOG_LEVEL", "INFO").upper())
    return handler


def new_request_id() -> str:
    return uuid.uuid4().hex[:16]


def clean_request_id(value: str | None) -> str:
    """The caller's id when it is a short safe token, else a fresh one, so a
    header can never inject newlines or markup into logs and responses."""
    if value and _VALID_ID.match(value):
        return value
    return new_request_id()


class RequestContextMixin:
    """Mix in before http.server.BaseHTTPRequestHandler (or a subclass)."""

    _request_token: contextvars.Token | None = None

    def parse_request(self) -> bool:
        ok = super().parse_request()  # type: ignore[misc]
        if ok:
            rid = clean_request_id(self.headers.get("X-Request-ID"))  # type: ignore[attr-defined]
            self._request_token = REQUEST_ID.set(rid)
        return ok

    def end_headers(self) -> None:
        rid = REQUEST_ID.get()
        if rid:
            self.send_header("X-Request-ID", rid)  # type: ignore[attr-defined]
        super().end_headers()  # type: ignore[misc]

    def handle_one_request(self) -> None:
        try:
            super().handle_one_request()  # type: ignore[misc]
        finally:
            if self._request_token is not None:
                REQUEST_ID.reset(self._request_token)
                self._request_token = None
