from __future__ import annotations

import argparse
import json
import subprocess
import sys
from dataclasses import asdict
from pathlib import Path
from typing import Any, Mapping, Sequence

from .errors import RenderError, SelectionError, SubscriptionError
from .models import SubscriptionNode
from .output.renderer import render_v2ray_config
from .selection import select_node_by_name
from .subscription.fetcher import DEFAULT_TIMEOUT, fetch_subscription
from .subscription.parser import parse_subscription


class CLIError(RuntimeError):
    """命令行异常。"""


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="ray_keeper",
        description="从机场订阅链接读取节点信息，后续将输出 V2Ray 配置。",
    )
    parser.add_argument(
        "--config",
        required=True,
        help="JSON 配置文件路径",
    )
    parser.add_argument(
        "--inspect",
        action="store_true",
        help="打印解析后的完整节点信息，便于调试与规则配置。",
    )
    return parser


def _load_config(path: Path) -> dict[str, Any]:
    if not path.exists():
        raise CLIError(f"配置文件不存在: {path}")
    if not path.is_file():
        raise CLIError(f"配置路径不是文件: {path}")

    try:
        raw_text = path.read_text(encoding="utf-8")
    except OSError as exc:
        raise CLIError(f"读取配置文件失败: {path}") from exc

    try:
        data = json.loads(raw_text)
    except json.JSONDecodeError as exc:
        raise CLIError(f"配置文件不是合法的 JSON: {path}") from exc

    if not isinstance(data, dict):
        raise CLIError("配置文件的顶层结构必须是对象 (JSON object)。")

    return data


def _validate_headers(headers: Any) -> Mapping[str, str] | None:
    if headers is None:
        return None
    if not isinstance(headers, Mapping):
        raise CLIError("subscription.headers 必须是对象，键值均为字符串。")

    validated: dict[str, str] = {}
    for key, value in headers.items():
        if not isinstance(key, str) or not isinstance(value, str):
            raise CLIError("subscription.headers 的键和值都必须是字符串。")
        validated[key] = value
    return validated


def _extract_subscription_settings(config: dict[str, Any]) -> tuple[str, Mapping[str, str] | None, float]:
    try:
        subscription = config["subscription"]
    except KeyError as exc:
        raise CLIError("配置文件缺少 subscription 字段。") from exc

    if not isinstance(subscription, dict):
        raise CLIError("subscription 字段必须是对象。")

    url = subscription.get("url")
    if not isinstance(url, str) or not url.strip():
        raise CLIError("subscription.url 必须是非空字符串。")

    headers = _validate_headers(subscription.get("headers"))

    timeout_value = subscription.get("timeout", DEFAULT_TIMEOUT)
    try:
        timeout = float(timeout_value)
    except (TypeError, ValueError) as exc:
        raise CLIError("subscription.timeout 必须是数字。") from exc
    if timeout <= 0:
        raise CLIError("subscription.timeout 必须大于 0。")

    return url.strip(), headers, timeout


def _extract_selection_name(config: dict[str, Any]) -> str:
    try:
        selection = config["selection"]
    except KeyError as exc:
        raise CLIError("配置文件缺少 selection 字段。") from exc

    if not isinstance(selection, dict):
        raise CLIError("selection 字段必须是对象。")

    name = selection.get("name")
    if not isinstance(name, str) or not name.strip():
        raise CLIError("selection.name 必须是非空字符串。")

    return name.strip()


def _extract_output_path(config: dict[str, Any], base_path: Path) -> Path:
    try:
        output_cfg = config["output"]
    except KeyError as exc:
        raise CLIError("配置文件缺少 output 字段。") from exc

    if not isinstance(output_cfg, dict):
        raise CLIError("output 字段必须是对象。")

    path_value = output_cfg.get("path")
    if not isinstance(path_value, str) or not path_value.strip():
        raise CLIError("output.path 必须是非空字符串。")

    raw_path = Path(path_value.strip())
    if not raw_path.is_absolute():
        return (base_path.parent / raw_path).resolve()
    return raw_path


def _extract_post_command(config: dict[str, Any]) -> str | None:
    post_command = config.get("post_command")
    if post_command is None:
        return None
    if not isinstance(post_command, str) or not post_command.strip():
        raise CLIError("post_command 必须是非空字符串。")
    return post_command.strip()


def _format_nodes(nodes: Sequence) -> str:
    payload = [asdict(node) for node in nodes]
    return json.dumps(payload, ensure_ascii=False, indent=2)


def _summarize_selection(node: SubscriptionNode, output_path: Path) -> Sequence[str]:
    display_name = node.remark or node.uri
    lines = [f"已匹配到目标节点: {display_name}"]

    lines.append(f"协议: {node.protocol}")

    if node.host or node.port is not None:
        host = node.host or "-"
        port = node.port if node.port is not None else "-"
        lines.append(f"地址: {host}:{port}")

    if node.sni:
        lines.append(f"SNI: {node.sni}")

    lines.append(f"配置文件已写入: {output_path}")

    return lines


def _run_post_command(command: str) -> None:
    print(f"执行后处理命令: {command}")
    try:
        subprocess.run(command, shell=True, check=True)
    except subprocess.CalledProcessError as exc:  # pragma: no cover - error path tested via CLI
        raise CLIError(
            f"后处理命令执行失败 (退出码 {exc.returncode}): {command}"
        ) from exc
    except OSError as exc:  # pragma: no cover
        raise CLIError(f"无法执行后处理命令: {command}") from exc


def main(argv: Sequence[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)
    config_path = Path(args.config)
    nodes: Sequence[SubscriptionNode] = []
    selected_node: SubscriptionNode | None = None
    output_path: Path | None = None
    post_command: str | None = None

    try:
        config = _load_config(config_path)
        post_command = _extract_post_command(config)
        url, headers, timeout = _extract_subscription_settings(config)
        raw_payload = fetch_subscription(url=url, headers=headers, timeout=timeout)
        nodes = parse_subscription(raw_payload)

        if args.inspect:
            print(_format_nodes(nodes))
            return 0

        selection_name = _extract_selection_name(config)
        output_path = _extract_output_path(config, config_path)
        selected_node = select_node_by_name(nodes, selection_name)
        render_v2ray_config(selected_node, output_path)

        if post_command:
            _run_post_command(post_command)

        print(
            "订阅已成功解析，共获取 {count} 个节点。".format(count=len(nodes))
        )
        for line in _summarize_selection(selected_node, output_path):
            print(line)
        print("如需查看完整节点列表，可使用 --inspect。")
        return 0
    except CLIError as exc:
        print(f"错误: {exc}", file=sys.stderr)
        return 1
    except SubscriptionError as exc:
        print(f"订阅处理失败: {exc}", file=sys.stderr)
        return 1
    except SelectionError as exc:
        print(f"节点选择失败: {exc}", file=sys.stderr)
        return 1
    except RenderError as exc:
        print(f"配置渲染失败: {exc}", file=sys.stderr)
        return 1

    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
