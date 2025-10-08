from __future__ import annotations

import pytest

from ray_keeper.errors import SelectionError
from ray_keeper.models import SubscriptionNode
from ray_keeper.selection import select_node_by_name


def _make_node(remark: str | None) -> SubscriptionNode:
    return SubscriptionNode(
        protocol="trojan",
        uri="uri",
        password=None,
        host=None,
        port=None,
        sni=None,
        remark=remark,
    )


def test_select_node_by_name_exact_match() -> None:
    nodes = [_make_node("节点A"), _make_node("节点B")]

    result = select_node_by_name(nodes, "节点B")

    assert result.remark == "节点B"


def test_select_node_by_name_trimmed_input() -> None:
    nodes = [_make_node("节点A")]

    result = select_node_by_name(nodes, "  节点A  ")

    assert result.remark == "节点A"


def test_select_node_by_name_not_found() -> None:
    nodes = [_make_node("节点A"), _make_node("节点B")]

    with pytest.raises(SelectionError) as excinfo:
        select_node_by_name(nodes, "节点C")

    assert "未找到名称为 '节点C' 的节点" in str(excinfo.value)


def test_select_node_by_name_empty_list() -> None:
    with pytest.raises(SelectionError) as excinfo:
        select_node_by_name([], "任意")

    assert "节点列表为空" in str(excinfo.value)


def test_select_node_by_name_invalid_target() -> None:
    nodes = [_make_node("节点A")]

    with pytest.raises(SelectionError) as excinfo:
        select_node_by_name(nodes, None)  # type: ignore[arg-type]

    assert "selection.name 必须是字符串" in str(excinfo.value)
