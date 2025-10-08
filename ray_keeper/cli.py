from __future__ import annotations

import argparse
import json
import subprocess
import sys
from dataclasses import asdict
from pathlib import Path
from typing import Mapping, Sequence
import time

from .config import AppConfig, ConfigurationError, LoopConfig, load_config
from .errors import RenderError, SelectionError, SubscriptionError
from .models import SubscriptionNode
from .output.renderer import build_v2ray_config, render_v2ray_config
from .selection import select_node_by_name
from .subscription.fetcher import fetch_subscription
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
    app_config: AppConfig | None = None,
    max_iterations: int | None = None,
) -> None:
    if app_config is None:
        raise CLIError("守护模式需要提供完整的配置对象。")
    loop_settings = app_config.loop
    if loop_settings is None:
        raise CLIError("配置缺少 loop 段落，无法进入守护模式。")

    subscription_cfg = app_config.subscription
    selection_cfg = app_config.selection
    output_cfg = app_config.output
    post_command = app_config.post_command

    url = subscription_cfg.url
    headers = subscription_cfg.headers
    timeout = subscription_cfg.timeout
    selection_name = selection_cfg.name
    output_path = output_cfg.path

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
    app_config: AppConfig | None = None

    try:
        try:
            app_config = load_config(config_path)
        except ConfigurationError as exc:
            raise CLIError(str(exc)) from exc

        loop_settings = app_config.loop

        if args.inspect and loop_settings is not None:
            raise CLIError("--inspect 与 loop 不能同时使用。")

        subscription_cfg = app_config.subscription
        selection_cfg = app_config.selection
        output_cfg = app_config.output
        post_command = app_config.post_command

        if args.inspect:
            raw_payload = fetch_subscription(
                url=subscription_cfg.url,
                headers=subscription_cfg.headers,
                timeout=subscription_cfg.timeout,
            )
            nodes = parse_subscription(raw_payload)
            print(_format_nodes(nodes))
            return 0

        if loop_settings is not None:
            _run_loop(app_config=app_config)
            return 0

        raw_payload = fetch_subscription(
            url=subscription_cfg.url,
            headers=subscription_cfg.headers,
            timeout=subscription_cfg.timeout,
        )
        nodes = parse_subscription(raw_payload)

        selected_node = select_node_by_name(nodes, selection_cfg.name)
        render_v2ray_config(selected_node, output_cfg.path)

        if post_command:
            _run_post_command(post_command)

        print(
            "订阅已成功解析，共获取 {count} 个节点。".format(count=len(nodes))
        )
        for line in _summarize_selection(selected_node, output_cfg.path):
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
