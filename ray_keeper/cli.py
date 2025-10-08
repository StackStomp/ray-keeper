from __future__ import annotations

import argparse
import json
import logging
from logging.handlers import RotatingFileHandler
import subprocess
import time
from dataclasses import asdict
from pathlib import Path
from typing import Mapping, Sequence

from .config import AppConfig, ConfigurationError, LoopConfig, LogConfig, load_config
from .errors import RenderError, SelectionError, SubscriptionError
from .models import SubscriptionNode
from .output.renderer import build_v2ray_config, render_v2ray_config
from .selection import select_node_by_name
from .subscription.fetcher import fetch_subscription
from .subscription.parser import parse_subscription
from .web.server import LogWebServer, start_log_service


logger = logging.getLogger(__name__)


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
    lines = [f"Matched node: {display_name}"]

    lines.append(f"Protocol: {node.protocol}")

    if node.host or node.port is not None:
        host = node.host or "-"
        port = node.port if node.port is not None else "-"
        lines.append(f"Address: {host}:{port}")

    if node.sni:
        lines.append(f"SNI: {node.sni}")

    lines.append(f"Configuration written to: {output_path}")

    return lines


def _run_post_command(command: str) -> None:
    logger.info("Running post command: %s", command)
    try:
        subprocess.run(command, shell=True, check=True)
    except subprocess.CalledProcessError as exc:  # pragma: no cover - error path tested via CLI
        raise CLIError(
            f"Post command failed (exit code {exc.returncode}): {command}"
        ) from exc
    except OSError as exc:  # pragma: no cover
        raise CLIError(f"Unable to execute post command: {command}") from exc


def _render_config_text(node: SubscriptionNode) -> str:
    config_payload = build_v2ray_config(node)
    return json.dumps(config_payload, ensure_ascii=False, indent=2)


def _write_text(path: Path, content: str) -> None:
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
    except OSError as exc:
        raise CLIError(f"Failed to write configuration file: {path}") from exc


def _configure_file_logging(log_config: LogConfig | None) -> None:
    if log_config is None:
        return

    root_logger = logging.getLogger()

    try:
        log_config.path.parent.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise CLIError(f"Failed to create log directory: {log_config.path.parent}") from exc

    for handler in list(root_logger.handlers):
        if isinstance(handler, RotatingFileHandler) and getattr(handler, "baseFilename", None) == str(log_config.path):
            root_logger.removeHandler(handler)
            try:
                handler.close()
            except Exception:  # pragma: no cover - best effort cleanup
                pass

    try:
        file_handler = RotatingFileHandler(
            log_config.path,
            maxBytes=log_config.max_size,
            backupCount=log_config.backup_count,
            encoding="utf-8",
        )
    except OSError as exc:
        raise CLIError(f"Failed to initialise log file: {log_config.path}") from exc

    file_handler.setLevel(log_config.level)
    file_handler.setFormatter(
        logging.Formatter(
            "%(asctime)s %(levelname)s %(name)s: %(message)s",
            datefmt="%Y-%m-%d %H:%M:%S",
        )
    )
    root_logger.addHandler(file_handler)

    if root_logger.level > log_config.level:
        root_logger.setLevel(log_config.level)

    logger.info("File logging enabled: %s", log_config.path)


def _run_once(
    *,
    app_config: AppConfig | None = None,
    last_rendered_text: str | None = None,
    inspect: bool = False,
) -> str | None:
    """Run a single iteration of the configuration update process."""
    if app_config is None:
        raise CLIError("Application config is required.")

    raw_payload = fetch_subscription(
        url=app_config.subscription.url,
        headers=app_config.subscription.headers,
        timeout=app_config.subscription.timeout,
    )
    nodes = parse_subscription(raw_payload)

    if inspect:
        logger.info(_format_nodes(nodes))
        return None

    logger.info(
        "Subscription parsed successfully with %d nodes.",
        len(nodes),
    )

    selected_node = select_node_by_name(nodes, app_config.selection.name)
    logger.info(
        "Matched node: %s, protocol: %s, address: %s:%s",
        app_config.selection.name,
        selected_node.protocol,
        selected_node.host,
        selected_node.port,
    )
    rendered_text = _render_config_text(selected_node)

    existing_text = last_rendered_text
    if existing_text is None and app_config.output.path.exists():
        try:
            existing_text = app_config.output.path.read_text(encoding="utf-8")
        except OSError as exc:
            logger.warning("Unable to read existing config: %s", exc)

    if rendered_text != existing_text:
        _write_text(app_config.output.path, rendered_text)
        logger.info("Configuration written to: %s", app_config.output.path)
        logger.info("Use --inspect to view the full node list.")

        if app_config.post_command:
            try:
                _run_post_command(app_config.post_command)
            except CLIError as exc:
                logger.warning("Post command failed: %s", exc)
        return rendered_text

    logger.info("Configuration unchanged, skipping write.")
    return None

def _run_loop(
    *,
    app_config: AppConfig | None = None,
    max_iterations: int | None = None,
) -> None:
    if app_config is None:
        raise CLIError("Loop mode requires a full application config.")
    loop_settings = app_config.loop
    if loop_settings is None:
        raise CLIError("Loop settings are missing; cannot enter loop mode.")

    logger.info(
        "Loop started with %.2f minute interval. Press Ctrl+C to exit.",
        loop_settings.interval_minutes,
    )

    interval_seconds = loop_settings.interval_minutes * 60
    iteration = 0
    last_rendered_text: str | None = None
    if app_config.output.path.exists():
        try:
            last_rendered_text = app_config.output.path.read_text(encoding="utf-8")
        except OSError as exc:
            logger.warning("Unable to read existing config: %s", exc)

    while True:
        iteration += 1
        try:
            result = _run_once(
                app_config=app_config,
                last_rendered_text=last_rendered_text,
                inspect=False,
            )
            if result is not None:
                last_rendered_text = result
        except KeyboardInterrupt:
            logger.info("Termination signal received, exiting loop.")
            return
        except (SubscriptionError, SelectionError, RenderError, CLIError) as exc:
            logger.warning("Iteration %d failed: %s", iteration, exc)
        except Exception as exc:  # pragma: no cover - unexpected safety
            logger.error("Unexpected error in loop: %s", exc)

        if max_iterations is not None and iteration >= max_iterations:
            return

        try:
            time.sleep(interval_seconds)
        except KeyboardInterrupt:
            logger.info("Termination signal received, exiting loop.")
            return


def main(argv: Sequence[str] | None = None) -> int:
    if not logging.getLogger().handlers:
        logging.basicConfig(level=logging.INFO, format="%(message)s")

    parser = _build_parser()
    args = parser.parse_args(argv)
    config_path = Path(args.config)
    try:
        app_config = load_config(config_path)
    except ConfigurationError as exc:
        logger.error("Load config failed: %s", exc)
        return 1

    if args.inspect and app_config.loop is not None:
        logger.error("--inspect cannot be used with loop mode.")
        return 1

    web_server: LogWebServer | None = None

    try:
        _configure_file_logging(app_config.log)

        loop_settings = app_config.loop

        if args.inspect:
            _run_once(app_config=app_config, inspect=True)
        elif loop_settings is not None:
            if loop_settings.web is not None:
                log_path = app_config.log.path if app_config.log is not None else None
                if log_path is None:
                    logger.warning("Web 日志接口已启用，但 log.path 未配置，无法提供日志内容。")
                try:
                    web_server = start_log_service(
                        host=loop_settings.web.host,
                        port=loop_settings.web.port,
                        log_path=log_path,
                    )
                except OSError as exc:
                    raise CLIError(f"Failed to start web interface: {exc}") from exc

            _run_loop(app_config=app_config)
        else:
            _run_once(app_config=app_config, inspect=False)
        return 0
    except KeyboardInterrupt:
        logger.info("Termination signal received, exiting loop.")
        return 0
    except CLIError as exc:
        logger.error("Error: %s", exc)
    except SubscriptionError as exc:
        logger.error("Subscription failed: %s", exc)
    except SelectionError as exc:
        logger.error("Selection failed: %s", exc)
    except RenderError as exc:
        logger.error("Rendering failed: %s", exc)
    except Exception as exc:
        logger.error("Unexpected error: %s", exc)

    finally:
        if web_server is not None:
            web_server.stop()

    return 1


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
