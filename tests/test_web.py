from __future__ import annotations

import io
import json
import sys
from pathlib import Path

from ray_keeper.web.server import LogReader, create_app


def _call_app(app, path: str, query: str = ""):
    status: dict[str, str] = {}
    headers: dict[str, dict[str, str]] = {}

    def start_response(status_line, header_list, exc_info=None):  # noqa: ANN001
        status["status"] = status_line
        headers["headers"] = dict(header_list)

    environ = {
        "REQUEST_METHOD": "GET",
        "PATH_INFO": path,
        "SCRIPT_NAME": "",
        "QUERY_STRING": query,
        "SERVER_NAME": "localhost",
        "SERVER_PORT": "80",
        "wsgi.version": (1, 0),
        "wsgi.url_scheme": "http",
        "wsgi.input": io.BytesIO(b""),
        "wsgi.errors": sys.stderr,
        "wsgi.multithread": False,
        "wsgi.multiprocess": False,
        "wsgi.run_once": False,
    }

    body_parts = app(environ, start_response)
    try:
        payload = b"".join(body_parts)
    finally:
        if hasattr(body_parts, "close"):
            body_parts.close()  # type: ignore[attr-defined]

    body_text = payload.decode("utf-8")
    body = json.loads(body_text)
    return status["status"], headers["headers"], body


def test_log_reader_without_path():
    reader = LogReader(None)
    result = reader.read()
    assert result.available is False
    assert result.message is not None
    assert result.path is None


def test_log_reader_limit(tmp_path):
    log_path = tmp_path / "app.log"
    log_path.write_text("one\ntwo\nthree\n", encoding="utf-8")
    reader = LogReader(log_path)

    limited = reader.read(limit=2)
    assert limited.available is True
    assert limited.lines == ["two", "three"]
    assert limited.total_lines == 3
    assert limited.page is None
    assert limited.page_size is None
    assert limited.total_pages is None


def test_create_app_returns_logs(tmp_path):
    log_path = tmp_path / "app.log"
    log_path.write_text("line1\nline2\n", encoding="utf-8")
    app = create_app(LogReader(log_path))

    status, headers, body = _call_app(app, "/api/logs")

    assert status.startswith("200")
    assert headers["Content-Type"].startswith("application/json")
    assert body["status"] == "ok"
    assert body["lines"] == ["line1", "line2"]
    assert body["path"] == str(log_path)
    assert body["total_lines"] == 2
    assert "pagination" not in body


def test_create_app_limit_query(tmp_path):
    log_path = tmp_path / "app.log"
    log_path.write_text("a\nb\nc\n", encoding="utf-8")
    app = create_app(LogReader(log_path))

    status, _, body = _call_app(app, "/api/logs", "limit=1")

    assert status.startswith("200")
    assert body["lines"] == ["c"]
    assert body["total_lines"] == 3


def test_create_app_invalid_limit(tmp_path):
    log_path = tmp_path / "app.log"
    log_path.write_text("a\n", encoding="utf-8")
    app = create_app(LogReader(log_path))

    status, _, body = _call_app(app, "/api/logs", "limit=abc")

    assert status.startswith("400")
    assert body["status"] == "error"


def test_create_app_root_endpoint(tmp_path):
    log_path = tmp_path / "app.log"
    log_path.write_text("root1\nroot2\nroot3\n", encoding="utf-8")
    app = create_app(LogReader(log_path))

    status, _, body = _call_app(app, "/")

    assert status.startswith("200")
    assert body["service"] == "ray-keeper-log"
    assert "/api/logs" in body["endpoints"]
    assert body["lines"] == ["root1", "root2", "root3"]
    pagination = body["pagination"]
    assert pagination["page"] == 1
    assert pagination["page_size"] == 200
    assert pagination["total_lines"] == 3
    assert pagination["total_pages"] == 1
    assert pagination["has_next"] is False
    assert pagination["has_prev"] is False


def test_create_app_missing_file(tmp_path):
    log_path = tmp_path / "missing.log"
    app = create_app(LogReader(log_path))

    status, _, body = _call_app(app, "/api/logs")

    assert status.startswith("200")
    assert body["status"] == "unavailable"
    assert "日志文件尚未生成" in body["message"]
    assert body["total_lines"] == 0
    assert "pagination" not in body


def test_create_app_logs_pagination(tmp_path):
    log_path = tmp_path / "app.log"
    lines = [f"line-{i}" for i in range(1, 11)]
    log_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    app = create_app(LogReader(log_path))

    status, _, body = _call_app(app, "/api/logs", "page=2&page_size=3")

    assert status.startswith("200")
    assert body["lines"] == ["line-4", "line-5", "line-6"]
    pagination = body["pagination"]
    assert pagination["page"] == 2
    assert pagination["page_size"] == 3
    assert pagination["total_pages"] == 4
    assert pagination["total_lines"] == 10
    assert pagination["has_next"] is True
    assert pagination["has_prev"] is True


def test_create_app_logs_pagination_out_of_range(tmp_path):
    log_path = tmp_path / "app.log"
    lines = [f"line-{i}" for i in range(1, 5)]
    log_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    app = create_app(LogReader(log_path))

    status, _, body = _call_app(app, "/api/logs", "page=10&page_size=2")

    assert status.startswith("200")
    assert body["lines"] == ["line-3", "line-4"]
    pagination = body["pagination"]
    assert pagination["page"] == 2
    assert pagination["has_next"] is False
    assert pagination["has_prev"] is True