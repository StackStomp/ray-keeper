from __future__ import annotations

import base64
import binascii
import json
from typing import List

from ..errors import SubscriptionParseError
from ..models import SubscriptionNode

__all__ = ["parse_subscription"]


def parse_subscription(payload: str) -> List[SubscriptionNode]:
    """Parse raw subscription payload into structured nodes.

    The payload may itself be base64 编码的整体订阅字符串，也可能已经是逐行的
    V2Ray/其他协议链接。本函数会尝试自动识别 vmess 节点并提取名称。
    """

    normalized = payload.strip()
    if not normalized:
        raise SubscriptionParseError("订阅内容为空，无法解析节点。")

    decoded = _decode_payload(normalized)
    lines = [line.strip() for line in decoded.splitlines() if line.strip()]

    nodes: List[SubscriptionNode] = []
    for line in lines:
        try:
            node = _parse_single_line(line)
        except SubscriptionParseError:
            raise
        except Exception as exc:  # pragma: no cover - defensive guard
            raise SubscriptionParseError(f"解析节点时出现未知错误: {line}") from exc
        nodes.append(node)

    if not nodes:
        raise SubscriptionParseError("未在订阅内容中找到任何节点。")

    return nodes


def _decode_payload(payload: str) -> str:
    decoded = _try_base64_decode(payload)
    return decoded if decoded is not None else payload


def _try_base64_decode(payload: str) -> str | None:
    compact = "".join(payload.split())
    if not compact:
        return None

    padding = (-len(compact)) % 4
    if padding:
        compact += "=" * padding

    try:
        decoded_bytes = base64.urlsafe_b64decode(compact.encode("utf-8"))
    except (binascii.Error, ValueError):
        return None

    try:
        decoded_text = decoded_bytes.decode("utf-8")
    except UnicodeDecodeError:
        return None

    if "vmess://" in decoded_text or "ss://" in decoded_text or "trojan://" in decoded_text:
        return decoded_text

    return None


def _parse_single_line(line: str) -> SubscriptionNode:
    if line.startswith("vmess://"):
        return _parse_vmess_line(line)

    # 未识别的协议，直接把整行作为名称和 URI 返回
    return SubscriptionNode(name=line, uri=line)


def _parse_vmess_line(line: str) -> SubscriptionNode:
    encoded = line[len("vmess://") :]
    try:
        padding = (-len(encoded)) % 4
        if padding:
            encoded += "=" * padding
        node_bytes = base64.urlsafe_b64decode(encoded.encode("utf-8"))
        data = json.loads(node_bytes.decode("utf-8"))
    except (json.JSONDecodeError, UnicodeDecodeError, ValueError, binascii.Error) as exc:
        raise SubscriptionParseError("vmess 节点格式错误，无法解析。") from exc

    name = _extract_name(data)
    if not isinstance(name, str) or not name.strip():
        raise SubscriptionParseError("vmess 节点缺少有效名称字段。")

    return SubscriptionNode(name=name.strip(), uri=line)


def _extract_name(data: dict) -> str:
    for key in ("ps", "name", "remark", "tag"):
        value = data.get(key)
        if isinstance(value, str) and value.strip():
            return value

    # fallback 使用地址 + 端口
    host = data.get("add")
    port = data.get("port")
    if host and port:
        return f"{host}:{port}"

    raise SubscriptionParseError("无法为节点生成名称。")
