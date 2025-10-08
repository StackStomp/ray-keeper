from __future__ import annotations

import json
import logging
import threading
from dataclasses import dataclass
from pathlib import Path
from math import ceil
from typing import Any
from wsgiref.simple_server import WSGIServer, make_server
from socketserver import ThreadingMixIn

from bottle import Bottle, request, response


logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class LogResult:
    available: bool
    lines: list[str]
    message: str | None
    path: str | None
    total_lines: int
    page: int | None = None
    page_size: int | None = None
    total_pages: int | None = None


class LogReader:
    """Utility to load and slice log file contents."""

    def __init__(self, log_path: Path | None) -> None:
        self._log_path = log_path

    @property
    def path(self) -> Path | None:
        return self._log_path

    def read(
        self,
        *,
        limit: int | None = None,
        page: int | None = None,
        page_size: int | None = None,
    ) -> LogResult:
        if self._log_path is None:
            return LogResult(
                available=False,
                lines=[],
                message="未配置 log.path，无法提供日志内容。",
                path=None,
                total_lines=0,
            )

        log_path = self._log_path
        if not log_path.exists():
            return LogResult(
                available=False,
                lines=[],
                message="日志文件尚未生成。",
                path=str(log_path),
                total_lines=0,
            )

        try:
            text = log_path.read_text(encoding="utf-8")
        except OSError as exc:
            return LogResult(
                available=False,
                lines=[],
                message=f"读取日志文件失败: {exc}",
                path=str(log_path),
                total_lines=0,
            )

        lines = text.splitlines()
        total = len(lines)

        current_page: int | None = None
        total_pages: int | None = None
        page_size_value: int | None = None

        if page is not None or page_size is not None:
            if page_size is None or page_size <= 0:
                page_size_value = None
            else:
                page_size_value = page_size
            if page_size_value is not None and page_size_value > 0:
                total_pages = ceil(total / page_size_value) if total > 0 else 0
                if total_pages == 0:
                    current_page = 1 if page and page > 0 else 1
                    lines = []
                else:
                    current_page = page if page and page > 0 else 1
                    if current_page > total_pages:
                        current_page = total_pages
                    end = min(current_page * page_size_value, total)
                    start = max(end - page_size_value, 0)
                    lines = lines[start:end]
            else:
                # invalid page_size (<=0) falls back to no pagination but applies limit if provided
                if limit is not None and limit > 0:
                    lines = lines[-limit:]
        elif limit is not None and limit > 0:
            lines = lines[-limit:]

        return LogResult(
            available=True,
            lines=lines,
            message=None,
            path=str(log_path),
            total_lines=total,
            page=current_page,
            page_size=page_size_value,
            total_pages=total_pages,
        )


class _ThreadingWSGIServer(ThreadingMixIn, WSGIServer):
    daemon_threads = True


class LogWebServer:
    """Background WSGI server exposing log endpoints."""

    def __init__(self, host: str, port: int, app: Bottle) -> None:
        self._host = host
        self._port = port
        self._app = app
        self._server = make_server(host, port, app, server_class=_ThreadingWSGIServer)
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)

    @property
    def server_address(self) -> tuple[str, int]:
        return self._host, self._port

    def start(self) -> None:
        logger.info("Web interface listening on %s:%d", self._host, self._port)
        self._thread.start()

    def stop(self) -> None:
        try:
            self._server.shutdown()
        except Exception:  # pragma: no cover - best effort cleanup
            pass
        self._thread.join(timeout=2)
        logger.info("Web interface stopped")


def create_app(log_reader: LogReader) -> Bottle:
    app = Bottle()

    def _parse_positive_int(raw: str, field: str) -> int:
        try:
            value = int(raw)
        except (TypeError, ValueError):
            raise ValueError(f"{field} 参数必须是正整数。")
        if value < 1:
            raise ValueError(f"{field} 参数必须是正整数。")
        return value

    def _extract_params(*, default_page: int | None = None, default_page_size: int | None = None) -> tuple[int | None, int | None, int | None]:
        limit_param = request.query.get("limit")
        page_param = request.query.get("page")
        page_size_param = request.query.get("page_size")

        limit: int | None = None
        page: int | None = None
        page_size: int | None = None

        if limit_param:
            limit = _parse_positive_int(limit_param, "limit")
        if page_param:
            page = _parse_positive_int(page_param, "page")
        if page_size_param:
            page_size = _parse_positive_int(page_size_param, "page_size")

        if page is not None or page_size is not None or default_page is not None or default_page_size is not None:
            page = page or default_page or 1
            page_size = page_size or default_page_size or 200
            limit = None

        return limit, page, page_size

    def _make_payload(result: LogResult) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "status": "ok" if result.available else "unavailable",
            "path": result.path,
            "lines": result.lines,
            "total_lines": result.total_lines,
        }
        if result.message:
            payload["message"] = result.message

        if result.page_size:
            has_next = bool(
                result.total_pages
                and result.page
                and result.page_size
                and result.page < result.total_pages
            )
            has_prev = bool(result.page and result.page > 1)
            payload["pagination"] = {
                "page": result.page,
                "page_size": result.page_size,
                "total_pages": result.total_pages,
                "total_lines": result.total_lines,
                "has_next": has_next,
                "has_prev": has_prev,
            }

        return payload

    @app.get("/api/logs")
    def get_logs() -> str:
        try:
            limit, page, page_size = _extract_params()
        except ValueError as exc:
            response.status = 400
            payload = {
                "status": "error",
                "message": str(exc),
            }
            response.content_type = "application/json; charset=utf-8"
            return json.dumps(payload, ensure_ascii=False)

        result = log_reader.read(limit=limit, page=page, page_size=page_size)
        payload = _make_payload(result)

        response.content_type = "application/json; charset=utf-8"
        return json.dumps(payload, ensure_ascii=False)

    @app.get("/")
    def index() -> str:
        try:
            limit, page, page_size = _extract_params(default_page=1, default_page_size=200)
        except ValueError as exc:
            response.status = 400
            payload = {
                "status": "error",
                "message": str(exc),
            }
            response.content_type = "application/json; charset=utf-8"
            return json.dumps(payload, ensure_ascii=False)

        result = log_reader.read(limit=limit, page=page, page_size=page_size)
        payload = _make_payload(result)
        payload["service"] = "ray-keeper-log"
        payload["endpoints"] = ["/api/logs"]

        response.content_type = "application/json; charset=utf-8"
        return json.dumps(payload, ensure_ascii=False)

    return app


def start_log_service(*, host: str, port: int, log_path: Path | None) -> LogWebServer:
    log_reader = LogReader(log_path)
    app = create_app(log_reader)
    server = LogWebServer(host, port, app)
    server.start()
    return server
