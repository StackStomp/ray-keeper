from __future__ import annotations

import json
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
import logging
from pathlib import Path
from typing import Any, Mapping

LOG_DEFAULT_LEVEL = logging.INFO
LOG_DEFAULT_MAX_SIZE = 10 * 1024 * 1024
LOG_DEFAULT_BACKUP_COUNT = 5

from .subscription.fetcher import DEFAULT_TIMEOUT


class ConfigurationError(RuntimeError):
    """配置解析错误。"""


@dataclass(frozen=True)
class SubscriptionConfig:
    url: str
    timeout: float
    headers: Mapping[str, str] | None


@dataclass(frozen=True)
class SelectionConfig:
    name: str


@dataclass(frozen=True)
class OutputConfig:
    path: Path


@dataclass(frozen=True)
class LoopConfig:
    interval_minutes: float
    web: "WebConfig" | None = None


@dataclass(frozen=True)
class LogConfig:
    path: Path
    level: int
    max_size: int
    backup_count: int


@dataclass(frozen=True)
class WebConfig:
    host: str
    port: int


@dataclass(frozen=True)
class AppConfig:
    subscription: SubscriptionConfig
    selection: SelectionConfig
    output: OutputConfig
    loop: LoopConfig | None
    log: LogConfig | None
    post_command: str | None


def load_config(path: Path) -> AppConfig:
    data = _read_json(path)
    subscription = _parse_subscription(data)
    selection = _parse_selection(data)
    output = _parse_output(data, base_path=path)
    loop = _parse_loop(data)
    log = _parse_log(data, base_path=path)
    post_command = _parse_post_command(data)
    return AppConfig(
        subscription=subscription,
        selection=selection,
        output=output,
        loop=loop,
        log=log,
        post_command=post_command,
    )


def _read_json(path: Path) -> dict[str, Any]:
    if not path.exists():
        raise ConfigurationError(f"配置文件不存在: {path}")
    if not path.is_file():
        raise ConfigurationError(f"配置路径不是文件: {path}")

    try:
        raw_text = path.read_text(encoding="utf-8")
    except OSError as exc:  # pragma: no cover - IO error path
        raise ConfigurationError(f"读取配置文件失败: {path}") from exc

    try:
        data = json.loads(raw_text)
    except json.JSONDecodeError as exc:
        raise ConfigurationError(f"配置文件不是合法的 JSON: {path}") from exc

    if not isinstance(data, dict):
        raise ConfigurationError("配置文件的顶层结构必须是对象 (JSON object)。")

    return data


def _parse_subscription(config: Mapping[str, Any]) -> SubscriptionConfig:
    try:
        raw_subscription = config["subscription"]
    except KeyError as exc:
        raise ConfigurationError("配置文件缺少 subscription 字段。") from exc

    if not isinstance(raw_subscription, Mapping):
        raise ConfigurationError("subscription 字段必须是对象。")

    url = raw_subscription.get("url")
    if not isinstance(url, str) or not url.strip():
        raise ConfigurationError("subscription.url 必须是非空字符串。")

    headers = _parse_headers(raw_subscription.get("headers"))

    timeout_value = raw_subscription.get("timeout", DEFAULT_TIMEOUT)
    try:
        timeout = float(timeout_value)
    except (TypeError, ValueError) as exc:
        raise ConfigurationError("subscription.timeout 必须是数字。") from exc
    if timeout <= 0:
        raise ConfigurationError("subscription.timeout 必须大于 0。")

    return SubscriptionConfig(url=url.strip(), timeout=timeout, headers=headers)


def _parse_headers(headers: Any) -> Mapping[str, str] | None:
    if headers is None:
        return None
    if not isinstance(headers, Mapping):
        raise ConfigurationError("subscription.headers 必须是对象，键值均为字符串。")

    validated: dict[str, str] = {}
    for key, value in headers.items():
        if not isinstance(key, str) or not isinstance(value, str):
            raise ConfigurationError("subscription.headers 的键和值都必须是字符串。")
        validated[key] = value
    return validated


def _parse_selection(config: Mapping[str, Any]) -> SelectionConfig:
    try:
        raw_selection = config["selection"]
    except KeyError as exc:
        raise ConfigurationError("配置文件缺少 selection 字段。") from exc

    if not isinstance(raw_selection, Mapping):
        raise ConfigurationError("selection 字段必须是对象。")

    name = raw_selection.get("name")
    if not isinstance(name, str) or not name.strip():
        raise ConfigurationError("selection.name 必须是非空字符串。")

    return SelectionConfig(name=name.strip())


def _parse_output(config: Mapping[str, Any], *, base_path: Path) -> OutputConfig:
    try:
        raw_output = config["output"]
    except KeyError as exc:
        raise ConfigurationError("配置文件缺少 output 字段。") from exc

    if not isinstance(raw_output, Mapping):
        raise ConfigurationError("output 字段必须是对象。")

    path_value = raw_output.get("path")
    if not isinstance(path_value, str) or not path_value.strip():
        raise ConfigurationError("output.path 必须是非空字符串。")

    raw_path = Path(path_value.strip())
    if not raw_path.is_absolute():
        resolved = (base_path.parent / raw_path).resolve()
    else:
        resolved = raw_path

    return OutputConfig(path=resolved)


def _parse_loop(config: Mapping[str, Any]) -> LoopConfig | None:
    loop_cfg = config.get("loop")
    if loop_cfg is None:
        return None
    if not isinstance(loop_cfg, Mapping):
        raise ConfigurationError("loop 字段必须是对象。")

    if "interval_minutes" not in loop_cfg:
        raise ConfigurationError("loop.interval_minutes 必须提供。")

    interval_value = loop_cfg["interval_minutes"]
    try:
        interval = float(interval_value)
    except (TypeError, ValueError) as exc:
        raise ConfigurationError("loop.interval_minutes 必须是数字。") from exc

    if interval <= 0:
        raise ConfigurationError("loop.interval_minutes 必须大于 0。")

    web_cfg = _parse_loop_web(loop_cfg)

    return LoopConfig(interval_minutes=interval, web=web_cfg)


def _parse_loop_web(loop_cfg: Mapping[str, Any]) -> WebConfig | None:
    web_cfg = loop_cfg.get("web")
    if web_cfg is None:
        return None

    if not isinstance(web_cfg, Mapping):
        raise ConfigurationError("loop.web 字段必须是对象。")

    host_value = web_cfg.get("host", "127.0.0.1")
    if not isinstance(host_value, str) or not host_value.strip():
        raise ConfigurationError("loop.web.host 必须是非空字符串。")

    port_value = web_cfg.get("port")
    if port_value is None:
        raise ConfigurationError("loop.web.port 必须提供。")

    try:
        port = int(port_value)
    except (TypeError, ValueError) as exc:
        raise ConfigurationError("loop.web.port 必须是整数。") from exc

    if port < 1 or port > 65535:
        raise ConfigurationError("loop.web.port 必须在 1-65535 之间。")

    return WebConfig(host=host_value.strip(), port=port)


def _parse_log(config: Mapping[str, Any], *, base_path: Path) -> LogConfig | None:
    log_cfg = config.get("log")
    if log_cfg is None:
        return None
    if not isinstance(log_cfg, Mapping):
        raise ConfigurationError("log 字段必须是对象。")

    raw_path = log_cfg.get("path")
    if not isinstance(raw_path, str) or not raw_path.strip():
        raise ConfigurationError("log.path 必须是非空字符串。")

    path = Path(raw_path.strip())
    if not path.is_absolute():
        path = (base_path.parent / path).resolve()

    level = _parse_log_level(log_cfg.get("level"))
    max_size = _parse_log_size(log_cfg.get("max_size"))
    backup_count = _parse_backup_count(log_cfg.get("backup_count"))

    return LogConfig(
        path=path,
        level=level,
        max_size=max_size,
        backup_count=backup_count,
    )


def _parse_log_level(raw: Any) -> int:
    if raw is None:
        return LOG_DEFAULT_LEVEL

    if isinstance(raw, (int, float)):
        level = int(raw)
        if level <= 0:
            raise ConfigurationError("log.level 必须是合法的日志级别字符串或正整数。")
        return level

    if not isinstance(raw, str) or not raw.strip():
        raise ConfigurationError("log.level 必须是字符串或整数。")

    name = raw.strip().upper()
    level = getattr(logging, name, None)
    if not isinstance(level, int):
        raise ConfigurationError("log.level 仅支持 DEBUG/INFO/WARNING/ERROR/CRITICAL 或对应数值。")
    return level


def _parse_log_size(raw: Any) -> int:
    if raw is None:
        return LOG_DEFAULT_MAX_SIZE

    multiplier_map = {
        "MB": Decimal(1024 * 1024),
        "KB": Decimal(1024),
        "B": Decimal(1),
    }

    if isinstance(raw, (int, float)):
        size = int(raw)
    elif isinstance(raw, str):
        text = raw.strip().upper()
        if not text:
            raise ConfigurationError("log.max_size 必须是正数，支持 10MB/10KB/10B 或纯数字。")

        unit = "B"
        number_part = text
        for candidate in ("MB", "KB", "B"):
            if text.endswith(candidate):
                unit = candidate
                number_part = text[:-len(candidate)] if len(text) > len(candidate) else ""
                break

        if not number_part.strip():
            number_part = "0"

        try:
            decimal_value = Decimal(number_part.strip())
        except InvalidOperation as exc:
            raise ConfigurationError("log.max_size 格式错误，仅支持 10MB/10KB/10B 或纯数字。") from exc

        size_decimal = (decimal_value * multiplier_map[unit]).quantize(Decimal("1"), rounding=ROUND_HALF_UP)
        size = int(size_decimal)
    else:
        raise ConfigurationError("log.max_size 格式错误，仅支持 10MB/10KB/10B 或纯数字。")

    if size <= 0:
        raise ConfigurationError("log.max_size 必须大于 0。")
    return size


def _parse_backup_count(raw: Any) -> int:
    if raw is None:
        return LOG_DEFAULT_BACKUP_COUNT

    try:
        count = int(raw)
    except (TypeError, ValueError) as exc:
        raise ConfigurationError("log.backup_count 必须是整数。") from exc

    if count < 1:
        raise ConfigurationError("log.backup_count 必须大于等于 1。")
    return count


def _parse_post_command(config: Mapping[str, Any]) -> str | None:
    post_command = config.get("post_command")
    if post_command is None:
        return None
    if not isinstance(post_command, str) or not post_command.strip():
        raise ConfigurationError("post_command 必须是非空字符串。")
    return post_command.strip()
