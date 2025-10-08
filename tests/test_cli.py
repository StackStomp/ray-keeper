from __future__ import annotations

import json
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
    if loop_interval is not None:
        payload["loop"] = {"interval_minutes": loop_interval}
    path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")


def test_cli_runs_pipeline(monkeypatch: pytest.MonkeyPatch, tmp_path, capsys):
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

    exit_code = cli.main(["--config", str(config_path)])

    assert exit_code == 0
    assert captured["fetch_args"] == (
        "https://example.com/sub",
        {"X-Test": "1"},
        8.0,
    )
    assert captured["parse_payload"] == "raw-payload"

    out = capsys.readouterr()
    assert "1 个节点" in out.out
    assert "已匹配到目标节点: 节点1" in out.out
    assert "协议: trojan" in out.out
    assert "地址: mock.example.com:443" in out.out
    assert f"配置文件已写入: {output_path.resolve()}" in out.out
    assert "--inspect" in out.out
    assert "如需查看完整节点列表" in out.out
    assert output_path.exists()

    written = json.loads(output_path.read_text(encoding="utf-8"))
    server = written["outbounds"][0]["settings"]["servers"][0]
    assert server == {
        "address": "mock.example.com",
        "port": 443,
        "password": "id",
    }
    assert written["outbounds"][0]["streamSettings"]["tlsSettings"]["serverName"] == "mock.example.com"
    assert any(ob.get("protocol") == "freedom" for ob in written["outbounds"][1:])
    assert out.err == ""


def test_cli_runs_post_command(monkeypatch: pytest.MonkeyPatch, tmp_path, capsys):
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

    exit_code = cli.main(["--config", str(config_path)])

    assert exit_code == 0
    assert executed["command"] == "echo done"
    assert output_path.exists()

    out = capsys.readouterr()
    assert out.err == ""


def test_cli_inspect_mode(monkeypatch: pytest.MonkeyPatch, tmp_path, capsys):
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

    exit_code = cli.main(["--config", str(config_path), "--inspect"])

    assert exit_code == 0

    out = capsys.readouterr()
    printed = json.loads(out.out)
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
    assert out.err == ""
    assert not output_path.exists()


def test_cli_invalid_post_command(tmp_path, capsys):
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

    exit_code = cli.main(["--config", str(config_path)])

    assert exit_code == 1
    out = capsys.readouterr()
    assert "post_command 必须是非空字符串" in out.err


def test_cli_loop_invokes_runner(monkeypatch: pytest.MonkeyPatch, tmp_path, capsys):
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


def test_cli_loop_flag_also_invokes_runner(monkeypatch: pytest.MonkeyPatch, tmp_path, capsys):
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

def test_cli_loop_conflicts_with_inspect(tmp_path, capsys):
    config_path = tmp_path / "config.json"
    output_path = tmp_path / "generated.json"
    _write_config(config_path, output_path=output_path, loop_interval=1.0)

    exit_code = cli.main(["--config", str(config_path), "--inspect"])

    assert exit_code == 1
    out = capsys.readouterr()
    assert "--inspect 与 loop" in out.err


def test_run_loop_updates_only_on_change(monkeypatch: pytest.MonkeyPatch, tmp_path, capsys):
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

    cli._run_loop(  # type: ignore[attr-defined]
        app_config=app_config,
        max_iterations=2,
    )

    assert output_path.exists()
    rendered = json.loads(output_path.read_text(encoding="utf-8"))
    assert rendered["outbounds"][0]["protocol"] == "trojan"
    assert post_calls == ["echo hi"]

    out = capsys.readouterr()
    assert "配置无变化" in out.out


def test_cli_missing_config(tmp_path, capsys):
    missing = tmp_path / "does-not-exist.json"
    exit_code = cli.main(["--config", str(missing)])

    assert exit_code == 1

    out = capsys.readouterr()
    assert "配置文件不存在" in out.err
    assert out.out == ""


def test_cli_selection_not_found(monkeypatch: pytest.MonkeyPatch, tmp_path, capsys):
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

    exit_code = cli.main(["--config", str(config_path)])

    assert exit_code == 1

    out = capsys.readouterr()
    assert "节点选择失败" in out.err
    assert "未找到名称为 '不存在'" in out.err
    assert out.out == ""
    assert not output_path.exists()


def test_cli_render_non_trojan(monkeypatch: pytest.MonkeyPatch, tmp_path, capsys):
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

    exit_code = cli.main(["--config", str(config_path)])

    assert exit_code == 1

    out = capsys.readouterr()
    assert "配置渲染失败" in out.err
    assert "仅支持 Trojan" in out.err or "仅支持" in out.err
    assert not output_path.exists()


def test_cli_output_path_relative(monkeypatch: pytest.MonkeyPatch, tmp_path, capsys):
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
