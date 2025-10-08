from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Mapping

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


@dataclass(frozen=True)
class AppConfig:
    subscription: SubscriptionConfig
    selection: SelectionConfig
    output: OutputConfig
    loop: LoopConfig | None
    post_command: str | None


def load_config(path: Path) -> AppConfig:
    data = _read_json(path)
    subscription = _parse_subscription(data)
    selection = _parse_selection(data)
    output = _parse_output(data, base_path=path)
    loop = _parse_loop(data)
    post_command = _parse_post_command(data)
    return AppConfig(
        subscription=subscription,
        selection=selection,
        output=output,
        loop=loop,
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

    return LoopConfig(interval_minutes=interval)


def _parse_post_command(config: Mapping[str, Any]) -> str | None:
    post_command = config.get("post_command")
    if post_command is None:
        return None
    if not isinstance(post_command, str) or not post_command.strip():
        raise ConfigurationError("post_command 必须是非空字符串。")
    return post_command.strip()
