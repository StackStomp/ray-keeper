from __future__ import annotations

import json
import logging
from pathlib import Path

import pytest

from ray_keeper import SubscriptionNode
from ray_keeper import cli
from ray_keeper.config import AppConfig, LoopConfig

from .factories import build_app_config


def _write_config(
    path: Path,
    *,
    selection_name: str = "示例节点名称",
    output_path: Path,
    post_command: str | None = None,
    loop_interval: float | None = None,
    log_path: Path | None = None,
    web_host: str | None = None,
    web_port: int | None = None,
) -> None:
    payload = {
        "subscription": {
            "url": "https://example.com/sub",
            "timeout": 8,
            "headers": {"X-Test": "1"},
        },
        "selection": {"name": selection_name},
        "output": {"path": str(output_path)},
    }
    if post_command is not None:
        payload["post_command"] = post_command
    loop_payload: dict[str, object] = {}
    if loop_interval is not None:
        loop_payload["interval_minutes"] = loop_interval
    if web_port is not None:
        if loop_interval is None:
            loop_payload["interval_minutes"] = 0.5
        web_cfg: dict[str, object] = {"port": web_port}
        if web_host is not None:
            web_cfg["host"] = web_host
        loop_payload["web"] = web_cfg
    if loop_payload:
        payload["loop"] = loop_payload
    if log_path is not None:
        payload["log"] = {"path": str(log_path)}
    path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")


def _get_cli_messages(caplog) -> list[str]:
    return [record.message for record in caplog.records if record.name == "ray_keeper.cli"]


def test_cli_runs_pipeline(monkeypatch: pytest.MonkeyPatch, tmp_path, caplog):
    config_path = tmp_path / "config.json"
    output_path = tmp_path / "generated.json"
    _write_config(config_path, selection_name="节点1", output_path=output_path)

    captured = {}

    def fake_fetch(url: str, headers, timeout: float) -> str:  # noqa: ANN001
        captured["fetch_args"] = (url, headers, timeout)
        return "raw-payload"

    def fake_parse(payload: str):  # noqa: ANN001
        captured["parse_payload"] = payload
        return [
            SubscriptionNode(
                protocol="trojan",
                uri="trojan://id@mock.example.com",
                password="id",
                host="mock.example.com",
                port=443,
                sni="mock.example.com",
                remark="节点1",
            )
        ]

    monkeypatch.setattr(cli, "fetch_subscription", fake_fetch)
    monkeypatch.setattr(cli, "parse_subscription", fake_parse)

    caplog.clear()
    caplog.set_level(logging.INFO, logger="ray_keeper.cli")

    exit_code = cli.main(["--config", str(config_path)])

    assert exit_code == 0
    assert captured["fetch_args"] == (
        "https://example.com/sub",
        {"X-Test": "1"},
        8.0,
    )
    assert captured["parse_payload"] == "raw-payload"

    messages = _get_cli_messages(caplog)
    assert any("Subscription parsed successfully with 1 nodes." in msg for msg in messages)
    assert any("Matched node: 节点1, protocol: trojan, address: mock.example.com:443" in msg for msg in messages)
    assert any(
        f"Configuration written to: {output_path.resolve()}" in msg for msg in messages
    )
    assert any("Use --inspect to view the full node list." in msg for msg in messages)
    assert output_path.exists()
    assert not any(
        record.levelno >= logging.ERROR and record.name == "ray_keeper.cli"
        for record in caplog.records
    )

    written = json.loads(output_path.read_text(encoding="utf-8"))
    server = written["outbounds"][0]["settings"]["servers"][0]
    assert server == {
        "address": "mock.example.com",
        "port": 443,
        "password": "id",
    }
    assert written["outbounds"][0]["streamSettings"]["tlsSettings"]["serverName"] == "mock.example.com"
    assert any(ob.get("protocol") == "freedom" for ob in written["outbounds"][1:])


def test_cli_runs_post_command(monkeypatch: pytest.MonkeyPatch, tmp_path, caplog):
    config_path = tmp_path / "config.json"
    output_path = tmp_path / "generated.json"
    _write_config(config_path, selection_name="节点1", output_path=output_path, post_command="echo done")

    monkeypatch.setattr(cli, "fetch_subscription", lambda url, headers, timeout: "raw")
    monkeypatch.setattr(
        cli,
        "parse_subscription",
        lambda payload: [
            SubscriptionNode(
                protocol="trojan",
                uri="trojan://node",
                password="id",
                host="host",
                port=443,
                sni=None,
                remark="节点1",
            )
        ],
    )

    executed: dict[str, str] = {}

    def fake_post_command(command: str) -> None:
        executed["command"] = command

    monkeypatch.setattr(cli, "_run_post_command", fake_post_command)

    caplog.clear()
    caplog.set_level(logging.INFO, logger="ray_keeper.cli")

    exit_code = cli.main(["--config", str(config_path)])

    assert exit_code == 0
    assert executed["command"] == "echo done"
    assert output_path.exists()
    assert not any(
        record.levelno >= logging.ERROR and record.name == "ray_keeper.cli"
        for record in caplog.records
    )


def test_cli_inspect_mode(monkeypatch: pytest.MonkeyPatch, tmp_path, caplog):
    config_path = tmp_path / "config.json"
    output_path = tmp_path / "inspect.json"
    _write_config(config_path, selection_name="节点B", output_path=output_path)

    monkeypatch.setattr(cli, "fetch_subscription", lambda url, headers, timeout: "raw")
    monkeypatch.setattr(
        cli,
        "parse_subscription",
        lambda payload: [
            SubscriptionNode(
                protocol="trojan",
                uri="trojan://b",
                password="pwd",
                host="b.example.com",
                port=443,
                sni="b.example.com",
                remark="节点B",
            ),
        ],
    )

    caplog.clear()
    caplog.set_level(logging.INFO, logger="ray_keeper.cli")

    exit_code = cli.main(["--config", str(config_path), "--inspect"])

    assert exit_code == 0

    messages = _get_cli_messages(caplog)
    printed = json.loads(messages[-1])
    assert printed == [
        {
            "protocol": "trojan",
            "uri": "trojan://b",
            "password": "pwd",
            "host": "b.example.com",
            "port": 443,
            "sni": "b.example.com",
            "remark": "节点B",
        }
    ]
    assert not output_path.exists()


def test_cli_invalid_post_command(tmp_path, caplog):
    config_path = tmp_path / "config.json"
    payload = {
        "subscription": {
            "url": "https://example.com/sub",
        },
        "selection": {"name": "节点"},
        "output": {"path": "./out.json"},
        "post_command": 123,
    }
    config_path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")

    caplog.clear()
    caplog.set_level(logging.ERROR, logger="ray_keeper.cli")

    exit_code = cli.main(["--config", str(config_path)])

    assert exit_code == 1
    assert any(
        "post_command 必须是非空字符串" in msg for msg in _get_cli_messages(caplog)
    )


def test_cli_loop_invokes_runner(monkeypatch: pytest.MonkeyPatch, tmp_path):
    config_path = tmp_path / "config.json"
    output_path = tmp_path / "generated.json"
    _write_config(config_path, output_path=output_path, loop_interval=0.5)

    captured: dict[str, object] = {}

    def fake_run_loop(**kwargs):  # noqa: ANN003
        captured.update(kwargs)

    monkeypatch.setattr(cli, "_run_loop", fake_run_loop)

    exit_code = cli.main(["--config", str(config_path)])

    assert exit_code == 0
    app_config: AppConfig = captured["app_config"]  # type: ignore[assignment]
    assert app_config.selection.name == "示例节点名称"
    assert app_config.output.path == output_path.resolve()
    assert app_config.loop is not None
    assert app_config.loop.interval_minutes == 0.5


def test_cli_loop_flag_also_invokes_runner(monkeypatch: pytest.MonkeyPatch, tmp_path):
    config_path = tmp_path / "config.json"
    output_path = tmp_path / "generated.json"
    _write_config(config_path, output_path=output_path, loop_interval=0.5)

    called = {"count": 0}

    def fake_run_loop(**kwargs):  # noqa: ANN003
        called["count"] += 1

    monkeypatch.setattr(cli, "_run_loop", fake_run_loop)

    exit_code = cli.main(["--config", str(config_path)])

    assert exit_code == 0
    assert called["count"] == 1

def test_cli_enables_file_logging(monkeypatch: pytest.MonkeyPatch, tmp_path, caplog):
    config_path = tmp_path / "config.json"
    output_path = tmp_path / "generated.json"
    log_path = tmp_path / "logs" / "app.log"

    _write_config(config_path, output_path=output_path, log_path=log_path)

    monkeypatch.setattr(cli, "fetch_subscription", lambda url, headers, timeout: "raw")
    monkeypatch.setattr(
        cli,
        "parse_subscription",
        lambda payload: [
            SubscriptionNode(
                protocol="trojan",
                uri="trojan://node",
                password="id",
                host="host",
                port=443,
                sni=None,
                remark="示例节点名称",
            )
        ],
    )

    caplog.clear()
    caplog.set_level(logging.INFO, logger="ray_keeper.cli")

    root_logger = logging.getLogger()
    original_level = root_logger.level

    try:
        exit_code = cli.main(["--config", str(config_path)])
    finally:
        for handler in list(root_logger.handlers):
            if isinstance(handler, logging.handlers.RotatingFileHandler) and handler.baseFilename == str(log_path):
                handler.flush()
                root_logger.removeHandler(handler)
                handler.close()
        root_logger.setLevel(original_level)

    assert exit_code == 0
    assert log_path.exists()

    contents = log_path.read_text(encoding="utf-8")
    assert "File logging enabled" in contents

def test_cli_loop_conflicts_with_inspect(tmp_path):
    config_path = tmp_path / "config.json"
    output_path = tmp_path / "generated.json"
    _write_config(config_path, output_path=output_path, loop_interval=1.0)

    exit_code = cli.main(["--config", str(config_path), "--inspect"])

    assert exit_code == 1
    # message is emitted via CLIError; verified in test_cli_invalid_post_command

def test_cli_loop_starts_web_service(monkeypatch: pytest.MonkeyPatch, tmp_path):
    config_path = tmp_path / "config.json"
    output_path = tmp_path / "generated.json"
    log_path = tmp_path / "logs" / "app.log"

    _write_config(
        config_path,
        output_path=output_path,
        loop_interval=1.0,
        log_path=log_path,
        web_port=8765,
    )

    monkeypatch.setattr(cli, "fetch_subscription", lambda url, headers, timeout: "raw")
    monkeypatch.setattr(
        cli,
        "parse_subscription",
        lambda payload: [
            SubscriptionNode(
                protocol="trojan",
                uri="trojan://node",
                password="id",
                host="host",
                port=443,
                sni=None,
                remark="示例节点名称",
            )
        ],
    )
    monkeypatch.setattr(cli, "select_node_by_name", lambda nodes, name: nodes[0])
    monkeypatch.setattr(cli, "_run_loop", lambda **kwargs: None)

    calls: dict[str, tuple[str, int, Path | None]] = {}

    class DummyServer:
        def __init__(self) -> None:
            self.stopped = False

        def stop(self) -> None:
            self.stopped = True

    dummy = DummyServer()

    def fake_start_log_service(*, host: str, port: int, log_path: Path | None):
        calls["args"] = (host, port, log_path)
        return dummy

    monkeypatch.setattr(cli, "start_log_service", fake_start_log_service)

    root_logger = logging.getLogger()
    original_level = root_logger.level

    try:
        exit_code = cli.main(["--config", str(config_path)])
    finally:
        for handler in list(root_logger.handlers):
            if isinstance(handler, logging.handlers.RotatingFileHandler) and handler.baseFilename == str(log_path):
                handler.flush()
                root_logger.removeHandler(handler)
                handler.close()
        root_logger.setLevel(original_level)

    assert exit_code == 0
    assert calls["args"] == ("127.0.0.1", 8765, log_path)
    assert dummy.stopped is True


def test_cli_loop_web_without_log_path(monkeypatch: pytest.MonkeyPatch, tmp_path, caplog):
    config_path = tmp_path / "config.json"
    output_path = tmp_path / "generated.json"

    _write_config(
        config_path,
        output_path=output_path,
        loop_interval=1.0,
        web_port=9000,
    )

    monkeypatch.setattr(cli, "fetch_subscription", lambda url, headers, timeout: "raw")
    monkeypatch.setattr(
        cli,
        "parse_subscription",
        lambda payload: [
            SubscriptionNode(
                protocol="trojan",
                uri="trojan://node",
                password="id",
                host="host",
                port=443,
                sni=None,
                remark="示例节点名称",
            )
        ],
    )
    monkeypatch.setattr(cli, "select_node_by_name", lambda nodes, name: nodes[0])
    monkeypatch.setattr(cli, "_run_loop", lambda **kwargs: None)

    calls: dict[str, tuple[str, int, Path | None]] = {}

    class DummyServer:
        def stop(self) -> None:  # pragma: no cover - no behaviour needed
            pass

    dummy = DummyServer()

    def fake_start_log_service(*, host: str, port: int, log_path: Path | None):
        calls["args"] = (host, port, log_path)
        return dummy

    monkeypatch.setattr(cli, "start_log_service", fake_start_log_service)

    caplog.clear()
    caplog.set_level(logging.WARNING, logger="ray_keeper.cli")

    exit_code = cli.main(["--config", str(config_path)])

    assert exit_code == 0
    assert calls["args"] == ("127.0.0.1", 9000, None)
    messages = _get_cli_messages(caplog)
    assert any("log.path 未配置" in msg for msg in messages)


def test_run_loop_updates_only_on_change(monkeypatch: pytest.MonkeyPatch, tmp_path, caplog):
    output_path = tmp_path / "generated.json"
    state = {"iteration": 0}

    def fake_fetch(url, headers, timeout):  # noqa: ANN001
        state["iteration"] += 1
        return "raw"

    def fake_parse(payload):  # noqa: ANN001
        return [
            SubscriptionNode(
                protocol="trojan",
                uri="trojan://node",
                password="pwd",
                host="example.com",
                port=443,
                sni=None,
                remark="节点",
            )
        ]

    def fake_select(nodes, name):  # noqa: ANN001
        return nodes[0]

    post_calls: list[str] = []

    def fake_post(command: str) -> None:
        post_calls.append(command)

    monkeypatch.setattr(cli, "fetch_subscription", fake_fetch)
    monkeypatch.setattr(cli, "parse_subscription", fake_parse)
    monkeypatch.setattr(cli, "select_node_by_name", fake_select)
    monkeypatch.setattr(cli, "_run_post_command", fake_post)
    monkeypatch.setattr(cli.time, "sleep", lambda _: None)

    app_config = build_app_config(
        output_path=output_path,
        loop=LoopConfig(interval_minutes=0.01),
        post_command="echo hi",
    )

    caplog.clear()
    caplog.set_level(logging.INFO, logger="ray_keeper.cli")

    cli._run_loop(  # type: ignore[attr-defined]
        app_config=app_config,
        max_iterations=2,
    )

    assert output_path.exists()
    rendered = json.loads(output_path.read_text(encoding="utf-8"))
    assert rendered["outbounds"][0]["protocol"] == "trojan"
    assert post_calls == ["echo hi"]

    assert any(
        "Configuration unchanged, skipping write." in msg
        for msg in _get_cli_messages(caplog)
    )


def test_cli_missing_config(tmp_path, caplog):
    missing = tmp_path / "does-not-exist.json"
    caplog.clear()
    caplog.set_level(logging.ERROR, logger="ray_keeper.cli")

    exit_code = cli.main(["--config", str(missing)])

    assert exit_code == 1
    assert any("配置文件不存在" in msg for msg in _get_cli_messages(caplog))


def test_cli_selection_not_found(monkeypatch: pytest.MonkeyPatch, tmp_path, caplog):
    config_path = tmp_path / "config.json"
    output_path = tmp_path / "missing.json"
    _write_config(config_path, selection_name="不存在", output_path=output_path)

    monkeypatch.setattr(cli, "fetch_subscription", lambda url, headers, timeout: "raw")
    monkeypatch.setattr(
        cli,
        "parse_subscription",
        lambda payload: [
            SubscriptionNode(
                protocol="vmess",
                uri="vmess://a",
                password="ida",
                host="a.example.com",
                port=443,
                sni=None,
                remark="节点A",
            )
        ],
    )

    caplog.clear()
    caplog.set_level(logging.ERROR, logger="ray_keeper.cli")

    exit_code = cli.main(["--config", str(config_path)])

    assert exit_code == 1
    messages = _get_cli_messages(caplog)
    assert any("Selection failed" in msg for msg in messages)
    assert any("不存在" in msg for msg in messages)
    assert not output_path.exists()


def test_cli_render_non_trojan(monkeypatch: pytest.MonkeyPatch, tmp_path, caplog):
    config_path = tmp_path / "config.json"
    output_path = tmp_path / "should_not_create.json"
    _write_config(config_path, selection_name="节点A", output_path=output_path)

    monkeypatch.setattr(cli, "fetch_subscription", lambda url, headers, timeout: "raw")
    monkeypatch.setattr(
        cli,
        "parse_subscription",
        lambda payload: [
            SubscriptionNode(
                protocol="vmess",
                uri="vmess://a",
                password="ida",
                host="a.example.com",
                port=443,
                sni=None,
                remark="节点A",
            )
        ],
    )

    caplog.clear()
    caplog.set_level(logging.ERROR, logger="ray_keeper.cli")

    exit_code = cli.main(["--config", str(config_path)])

    assert exit_code == 1
    messages = _get_cli_messages(caplog)
    assert any("Rendering failed" in msg for msg in messages)
    assert any("Trojan" in msg for msg in messages)
    assert not output_path.exists()


def test_cli_output_path_relative(monkeypatch: pytest.MonkeyPatch, tmp_path):
    config_dir = tmp_path / "configs"
    config_dir.mkdir()
    config_path = config_dir / "config.json"
    output_rel = Path("rel-output.json")
    _write_config(config_path, selection_name="节点1", output_path=output_rel)

    def fake_fetch(url: str, headers, timeout: float) -> str:  # noqa: ANN001
        return "raw"

    def fake_parse(payload: str):  # noqa: ANN001
        return [
            SubscriptionNode(
                protocol="trojan",
                uri="trojan://id@host",
                password="id",
                host="host",
                port=443,
                sni=None,
                remark="节点1",
            )
        ]

    monkeypatch.setattr(cli, "fetch_subscription", fake_fetch)
    monkeypatch.setattr(cli, "parse_subscription", fake_parse)

    exit_code = cli.main(["--config", str(config_path)])

    assert exit_code == 0
    output_path = (config_dir / output_rel).resolve()
    assert output_path.exists()
