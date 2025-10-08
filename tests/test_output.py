from __future__ import annotations

import json
from pathlib import Path

import pytest

from ray_keeper.errors import RenderError
from ray_keeper.models import SubscriptionNode
from ray_keeper.output.renderer import render_v2ray_config


def _trojan_node(**overrides) -> SubscriptionNode:
    data = {
        "protocol": "trojan",
        "uri": "trojan://pwd@example.com",
        "password": "pwd",
        "host": "example.com",
        "port": 443,
        "sni": "sni.example.com",
        "remark": "示例",
    }
    data.update(overrides)
    return SubscriptionNode(**data)


def test_render_creates_v2ray_config(tmp_path: Path) -> None:
    output = tmp_path / "v2ray.json"

    render_v2ray_config(_trojan_node(), output)

    assert output.exists()
    content = json.loads(output.read_text(encoding="utf-8"))

    assert len(content["outbounds"]) >= 2
    trojan = content["outbounds"][0]
    direct = content["outbounds"][1]

    server = trojan["settings"]["servers"][0]
    assert server == {
        "address": "example.com",
        "port": 443,
        "password": "pwd",
    }
    assert (
        trojan["streamSettings"]["tlsSettings"]["serverName"]
        == "example.com"
    )
    assert direct["protocol"] == "freedom"


def test_render_requires_trojan(tmp_path: Path) -> None:
    output = tmp_path / "should_not_exist.json"

    with pytest.raises(RenderError):
        render_v2ray_config(_trojan_node(protocol="vmess"), output)

    assert not output.exists()


def test_render_requires_mandatory_fields(tmp_path: Path) -> None:
    output = tmp_path / "missing.json"

    with pytest.raises(RenderError) as excinfo:
        render_v2ray_config(_trojan_node(host=None), output)

    assert "缺少服务器地址" in str(excinfo.value)
    assert not output.exists()


def test_render_matches_expected_snapshot(tmp_path: Path) -> None:
    output = tmp_path / "snapshot.json"
    node = _trojan_node()

    render_v2ray_config(node, output)

    generated = json.loads(output.read_text(encoding="utf-8"))
    expected_path = Path(__file__).parent / "fixtures" / "v2ray_trojan_expected.json"
    expected = json.loads(expected_path.read_text(encoding="utf-8"))

    assert generated == expected
