from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List

from ..errors import RenderError
from ..models import SubscriptionNode

TROJAN_PROTOCOL = "trojan"

TEMPLATE_PATH = Path(__file__).with_name("templates").joinpath("v2ray_base.json")


def render_v2ray_config(node: SubscriptionNode, output_path: Path) -> None:
    filled = build_v2ray_config(node)
    _write_json(output_path, filled)


def build_v2ray_config(node: SubscriptionNode) -> Dict[str, Any]:
    if node.protocol.lower() != TROJAN_PROTOCOL:
        raise RenderError("当前仅支持 Trojan 协议的节点导出。")

    template = _load_template()
    return _apply_trojan_node(template, node)


def _load_template() -> Dict[str, Any]:
    try:
        text = TEMPLATE_PATH.read_text(encoding="utf-8")
    except OSError as exc:
        raise RenderError(f"读取 V2Ray 模板失败: {TEMPLATE_PATH}") from exc

    try:
        return json.loads(text)
    except json.JSONDecodeError as exc:
        raise RenderError("V2Ray 模板不是合法的 JSON。") from exc


def _apply_trojan_node(template: Dict[str, Any], node: SubscriptionNode) -> Dict[str, Any]:
    result = json.loads(json.dumps(template))  # deep copy

    outbounds = result.get("outbounds")
    if outbounds is None:
        raise RenderError("V2Ray 模板缺少 outbounds 配置。")
    if not isinstance(outbounds, list):
        raise RenderError("V2Ray 模板 outbounds 字段格式非法。")

    trojan_outbound = _build_trojan_outbound(node)
    outbounds.insert(0, trojan_outbound)

    return result


def _build_trojan_outbound(node: SubscriptionNode) -> Dict[str, Any]:
    if not node.host:
        raise RenderError("Trojan 节点缺少服务器地址。")
    if node.port is None:
        raise RenderError("Trojan 节点缺少端口信息。")
    if not node.password:
        raise RenderError("Trojan 节点缺少密码。")

    server: Dict[str, Any] = {
        "address": node.host,
        "port": node.port,
        "password": node.password,
    }

    outbound: Dict[str, Any] = {
        "tag": "proxy",
        "protocol": "trojan",
        "settings": {
            "servers": [server],
        },
        "streamSettings": {
            "security": "tls",
            "tlsSettings": {
                "allowInsecure": True,
                "serverName": node.host,
            },
        },
    }

    return outbound


def _write_json(path: Path, data: Dict[str, Any]) -> None:
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    except OSError as exc:
        raise RenderError(f"写入配置文件失败: {path}") from exc
