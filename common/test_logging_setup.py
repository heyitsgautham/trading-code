"""The shared service logging setup (common/logging_setup.py).

Run from the repo root: `uv run pytest common`
"""

import http.server
import io
import json
import logging
import socketserver
import threading
import urllib.request

import pytest

from common import logging_setup as ls


@pytest.fixture
def capture(monkeypatch):
    """Configure into a buffer and restore the root logger afterwards."""
    root = logging.getLogger()
    saved = (list(root.handlers), root.level)
    buf = io.StringIO()

    def setup(service="svc", fmt="json", level="INFO"):
        monkeypatch.setenv("LOG_FORMAT", fmt)
        monkeypatch.setenv("LOG_LEVEL", level)
        ls.configure(service, stream=buf)
        return buf

    yield setup
    root.handlers[:] = saved[0]
    root.setLevel(saved[1])


def lines(buf):
    return [json.loads(x) for x in buf.getvalue().splitlines()]


def test_json_records_carry_the_expected_keys(capture):
    buf = capture("alert-system")
    logging.getLogger("alert-system").warning("scan took %ss", 3)
    (rec,) = lines(buf)
    assert set(rec) == {"timestamp", "level", "logger", "message", "service"}
    assert rec["level"] == "WARNING" and rec["message"] == "scan took 3s"
    assert rec["logger"] == "alert-system" and rec["service"] == "alert-system"
    assert rec["timestamp"].endswith("+00:00")


def test_bound_request_id_is_logged(capture):
    buf = capture()
    token = ls.REQUEST_ID.set("abc123")
    try:
        logging.getLogger("x").info("inside")
    finally:
        ls.REQUEST_ID.reset(token)
    logging.getLogger("x").info("outside")
    inside, outside = lines(buf)
    assert inside["request_id"] == "abc123"
    assert "request_id" not in outside


def test_exceptions_include_the_traceback(capture):
    buf = capture()
    try:
        raise ValueError("bad chain")
    except ValueError:
        logging.getLogger("x").exception("fetch failed")
    (rec,) = lines(buf)
    assert "ValueError: bad chain" in rec["exc_info"]


def test_text_format_and_level(capture):
    buf = capture(fmt="text", level="WARNING")
    logging.getLogger("y").info("hidden")
    logging.getLogger("y").warning("shown")
    out = buf.getvalue()
    assert "hidden" not in out and "WARNING y shown" in out


def test_configure_twice_keeps_one_handler(capture):
    capture()
    capture()
    ours = [h for h in logging.getLogger().handlers if h.get_name() == "common.logging_setup"]
    assert len(ours) == 1


@pytest.mark.parametrize(
    ("value", "kept"),
    [
        ("req-42.a_b", True),
        ("", False),
        (None, False),
        ("x" * 65, False),
        ("bad\r\nInjected: 1", False),
        ("<script>", False),
    ],
)
def test_incoming_ids_are_kept_only_when_safe(value, kept):
    out = ls.clean_request_id(value)
    assert (out == value) is kept
    assert ls._VALID_ID.match(out)


class _Handler(ls.RequestContextMixin, http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        logging.getLogger("svc.handler").info("handling %s", self.path)
        body = b"ok"
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *a):
        pass


@pytest.fixture
def server():
    srv = socketserver.ThreadingTCPServer(("127.0.0.1", 0), _Handler)
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    yield f"http://127.0.0.1:{srv.server_address[1]}"
    srv.shutdown()
    srv.server_close()


def get(url, rid=None):
    req = urllib.request.Request(url, headers={"X-Request-ID": rid} if rid else {})
    with urllib.request.urlopen(req, timeout=5) as r:
        return r.headers.get("X-Request-ID")


def test_handler_echoes_and_logs_one_id_per_request(server, capture):
    buf = capture()
    assert get(server + "/a", "trace-1") == "trace-1"
    fresh = get(server + "/b")
    assert fresh and ls._VALID_ID.match(fresh) and fresh != "trace-1"
    assert get(server + "/c", "bad id with spaces") not in (None, "bad id with spaces")
    recs = [r for r in lines(buf) if r["logger"] == "svc.handler"]
    assert [r["request_id"] for r in recs[:2]] == ["trace-1", fresh]
    assert ls.REQUEST_ID.get() is None  # nothing leaks out of the request
