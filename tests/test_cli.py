from __future__ import annotations

import json
from pathlib import Path

import pytest

from ray_keeper import SubscriptionNode
from ray_keeper import cli


def _write_config(path: Path, *, selection_name: str = "示例节点名称") -> None:
    payload = {
        "subscription": {
            "url": "https://example.com/sub",
            "timeout": 8,
            "headers": {"X-Test": "1"},
        },
        "selection": {"name": selection_name},
        "output": {"path": "./output/config.json"},
    }
    path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")


def test_cli_runs_pipeline(monkeypatch: pytest.MonkeyPatch, tmp_path, capsys):
    config_path = tmp_path / "config.json"
    _write_config(config_path, selection_name="节点1")

    captured = {}

    def fake_fetch(url: str, headers, timeout: float) -> str:  # noqa: ANN001
        captured["fetch_args"] = (url, headers, timeout)
        return "raw-payload"

    def fake_parse(payload: str):  # noqa: ANN001
        captured["parse_payload"] = payload
        return [
            SubscriptionNode(
                protocol="vmess",
                uri="vmess://mock",
                password="id",
                host="mock.example.com",
                port=443,
                sni=None,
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
    assert "协议: vmess" in out.out
    assert "地址: mock.example.com:443" in out.out
    assert "--inspect" in out.out
    assert out.err == ""


def test_cli_inspect_mode(monkeypatch: pytest.MonkeyPatch, tmp_path, capsys):
    config_path = tmp_path / "config.json"
    _write_config(config_path, selection_name="节点A")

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
            ),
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
            "protocol": "vmess",
            "uri": "vmess://a",
            "password": "ida",
            "host": "a.example.com",
            "port": 443,
            "sni": None,
            "remark": "节点A",
        },
        {
            "protocol": "trojan",
            "uri": "trojan://b",
            "password": "pwd",
            "host": "b.example.com",
            "port": 443,
            "sni": "b.example.com",
            "remark": "节点B",
        },
    ]
    assert out.err == ""


def test_cli_missing_config(tmp_path, capsys):
    missing = tmp_path / "does-not-exist.json"
    exit_code = cli.main(["--config", str(missing)])

    assert exit_code == 1

    out = capsys.readouterr()
    assert "配置文件不存在" in out.err
    assert out.out == ""


def test_cli_selection_not_found(monkeypatch: pytest.MonkeyPatch, tmp_path, capsys):
    config_path = tmp_path / "config.json"
    _write_config(config_path, selection_name="不存在")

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
