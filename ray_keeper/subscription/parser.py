from __future__ import annotations

import ast
import base64
import binascii
import json
from typing import List, Optional
from urllib.parse import parse_qs, unquote, urlparse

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
    normalized = _maybe_unwrap_bytes_literal(line)

    if normalized.startswith("vmess://"):
        return _parse_vmess_line(normalized)

    return _parse_generic_uri(normalized)


def _maybe_unwrap_bytes_literal(content: str) -> str:
    if len(content) < 3 or content[0] != "b" or content[1] not in {'"', "'"}:
        return content

    quote = content[1]
    if content[-1] != quote:
        return content

    try:
        evaluated = ast.literal_eval(content)
    except (ValueError, SyntaxError):
        return content

    if not isinstance(evaluated, bytes):
        return content

    try:
        return evaluated.decode("utf-8")
    except UnicodeDecodeError:
        return content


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

    remark = _extract_name(data)
    host = _ensure_str(data.get("add"))
    port = _parse_port(data.get("port"))
    password = _ensure_str(data.get("id"))
    sni = _first_str(
        data.get("sni"),
        data.get("host"),
        data.get("serverName"),
    )

    return SubscriptionNode(
        protocol="vmess",
        uri=line,
        password=password,
        host=host,
        port=port,
        sni=sni,
        remark=remark,
    )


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


def _parse_generic_uri(uri: str) -> SubscriptionNode:
    parsed = urlparse(uri)

    protocol = parsed.scheme.lower() if parsed.scheme else "unknown"
    host = parsed.hostname
    port = parsed.port
    password = parsed.password or parsed.username

    query = parse_qs(parsed.query)
    sni = _first_list_value(query, "sni", "peer", "host")

    remark = unquote(parsed.fragment) if parsed.fragment else None

    return SubscriptionNode(
        protocol=protocol,
        uri=uri,
        password=password,
        host=host,
        port=port,
        sni=sni,
        remark=remark,
    )


def _first_list_value(query: dict[str, List[str]], *keys: str) -> Optional[str]:
    for key in keys:
        values = query.get(key)
        if values:
            for value in values:
                if value:
                    return value
    return None


def _first_str(*values: Optional[str]) -> Optional[str]:
    for value in values:
        if isinstance(value, str) and value.strip():
            return value.strip()
    return None


def _parse_port(value: object) -> Optional[int]:
    if value is None:
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _ensure_str(value: object) -> Optional[str]:
    if isinstance(value, str) and value.strip():
        return value.strip()
    return None
