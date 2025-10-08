from __future__ import annotations

from typing import Sequence

from ..errors import SelectionError
from ..models import SubscriptionNode

__all__ = ["select_node_by_name"]


def select_node_by_name(nodes: Sequence[SubscriptionNode], target_name: str) -> SubscriptionNode:
    """Select the first node whose remark exactly matches ``target_name``.

    Args:
        nodes: Iterable of subscription nodes.
        target_name: Name to match against ``SubscriptionNode.remark``.

    Returns:
        The first matching :class:`SubscriptionNode`.

    Raises:
        SelectionError: If ``target_name`` is invalid, ``nodes`` is empty,
            or no node matches the provided name.
    """

    normalized_target = _normalize_target(target_name)

    node_list: list[SubscriptionNode] = list(nodes)
    if not node_list:
        raise SelectionError("节点列表为空，无法进行选择。")

    for node in node_list:
        candidate = _normalize_node_name(node)
        if candidate is not None and candidate == normalized_target:
            return node

    available = [name for name in (_normalize_node_name(node) for node in node_list) if name]
    message = f"未找到名称为 '{normalized_target}' 的节点。"
    if available:
        preview = ", ".join(available[:5])
        suffix = "…" if len(available) > 5 else ""
        message += f" 可用名称: {preview}{suffix}"
    raise SelectionError(message)


def _normalize_target(name: str) -> str:
    if not isinstance(name, str):
        raise SelectionError("selection.name 必须是字符串。")

    stripped = name.strip()
    if not stripped:
        raise SelectionError("selection.name 不能为空字符串。")
    return stripped


def _normalize_node_name(node: SubscriptionNode) -> str | None:
    if node.remark is None:
        return None
    stripped = node.remark.strip()
    return stripped if stripped else None
