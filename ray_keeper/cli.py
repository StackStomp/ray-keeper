from __future__ import annotations

import argparse
import json
import subprocess
import sys
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Mapping, Sequence
import time

from .errors import RenderError, SelectionError, SubscriptionError
from .models import SubscriptionNode
from .output.renderer import build_v2ray_config, render_v2ray_config
from .selection import select_node_by_name
from .subscription.fetcher import DEFAULT_TIMEOUT, fetch_subscription
from .subscription.parser import parse_subscription


class CLIError(RuntimeError):
    """命令行异常。"""


@dataclass(frozen=True)
class LoopSettings:
    interval_minutes: float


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


def _extract_loop_settings(config: dict[str, Any]) -> LoopSettings | None:
    loop_cfg = config.get("loop")
    if loop_cfg is None:
        return None
    if not isinstance(loop_cfg, dict):
        raise CLIError("loop 字段必须是对象。")

    if "interval_minutes" not in loop_cfg:
        raise CLIError("loop.interval_minutes 必须提供。")

    interval_value = loop_cfg["interval_minutes"]
    try:
        interval = float(interval_value)
    except (TypeError, ValueError) as exc:
        raise CLIError("loop.interval_minutes 必须是数字。") from exc

    if interval <= 0:
        raise CLIError("loop.interval_minutes 必须大于 0。")

    return LoopSettings(interval_minutes=interval)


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


def _render_config_text(node: SubscriptionNode) -> str:
    config_payload = build_v2ray_config(node)
    return json.dumps(config_payload, ensure_ascii=False, indent=2)


def _write_text(path: Path, content: str) -> None:
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
    except OSError as exc:
        raise CLIError(f"写入配置文件失败: {path}") from exc


def _run_loop(
    *,
    url: str,
    headers: Mapping[str, str] | None,
    timeout: float,
    selection_name: str,
    output_path: Path,
    post_command: str | None,
    loop_settings: LoopSettings,
    max_iterations: int | None = None,
) -> None:
    print(
        "守护模式已启动，间隔 {minutes:g} 分钟。按 Ctrl+C 退出。".format(
            minutes=loop_settings.interval_minutes
        )
    )

    interval_seconds = loop_settings.interval_minutes * 60
    iteration = 0

    while True:
        iteration += 1
        try:
            raw_payload = fetch_subscription(url=url, headers=headers, timeout=timeout)
            nodes = parse_subscription(raw_payload)
            selected_node = select_node_by_name(nodes, selection_name)
            rendered_text = _render_config_text(selected_node)

            existing_text = None
            if output_path.exists():
                try:
                    existing_text = output_path.read_text(encoding="utf-8")
                except OSError as exc:
                    print(
                        f"[循环] 无法读取现有配置: {exc}",
                        file=sys.stderr,
                    )

            changed = rendered_text != existing_text

            print(
                "[循环] 第 {iteration} 次执行，抓取到 {count} 个节点。".format(
                    iteration=iteration, count=len(nodes)
                )
            )

            if changed:
                _write_text(output_path, rendered_text)
                for line in _summarize_selection(selected_node, output_path):
                    print(line)
                print("如需查看完整节点列表，可使用 --inspect。")

                if post_command:
                    try:
                        _run_post_command(post_command)
                    except CLIError as exc:
                        print(f"[循环] 后处理命令失败: {exc}", file=sys.stderr)
            else:
                print("[循环] 配置无变化，跳过写入。")

        except KeyboardInterrupt:
            print("收到终止信号，守护循环结束。")
            return
        except (SubscriptionError, SelectionError, RenderError, CLIError) as exc:
            print(f"[循环] 第 {iteration} 次执行失败: {exc}", file=sys.stderr)
        except Exception as exc:  # pragma: no cover - unexpected safety
            print(f"[循环] 未预期异常: {exc}", file=sys.stderr)

        if max_iterations is not None and iteration >= max_iterations:
            return

        try:
            time.sleep(interval_seconds)
        except KeyboardInterrupt:
            print("收到终止信号，守护循环结束。")
            return


def main(argv: Sequence[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)
    config_path = Path(args.config)
    nodes: Sequence[SubscriptionNode] = []
    selected_node: SubscriptionNode | None = None
    output_path: Path | None = None
    post_command: str | None = None
    loop_settings: LoopSettings | None = None

    try:
        # load and check all config/options
        config = _load_config(config_path)
        loop_settings = _extract_loop_settings(config)

        if args.inspect and loop_settings is not None:
            raise CLIError("--inspect 与 loop 不能同时使用。")

        post_command = _extract_post_command(config)
        url, headers, timeout = _extract_subscription_settings(config)
        selection_name = _extract_selection_name(config)
        output_path = _extract_output_path(config, config_path)

        if args.inspect:
            raw_payload = fetch_subscription(url=url, headers=headers, timeout=timeout)
            nodes = parse_subscription(raw_payload)
            print(_format_nodes(nodes))
            return 0

        if loop_settings is not None:
            _run_loop(
                url=url,
                headers=headers,
                timeout=timeout,
                selection_name=selection_name,
                output_path=output_path,
                post_command=post_command,
                loop_settings=loop_settings,
            )
            return 0

        raw_payload = fetch_subscription(url=url, headers=headers, timeout=timeout)
        nodes = parse_subscription(raw_payload)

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
