from __future__ import annotations

import base64
import json
from typing import Dict, Optional

import httpx
import pytest

from ray_keeper.errors import SubscriptionFetchError, SubscriptionParseError
from ray_keeper.subscription.fetcher import fetch_subscription
from ray_keeper.subscription.parser import parse_subscription


class DummyResponse:
    def __init__(self, text: str, status_code: int, url: str):
        self.text = text
        self.status_code = status_code
        self._url = url

    def raise_for_status(self) -> None:
        if self.status_code >= 400:
            request = httpx.Request("GET", self._url)
            response = httpx.Response(self.status_code, request=request)
            raise httpx.HTTPStatusError("HTTP error", request=request, response=response)


class DummyClient:
    def __init__(self, *, response: DummyResponse, exception: Optional[Exception] = None, timeout: float):
        self.response = response
        self.exception = exception
        self.timeout = timeout
        self.captured_headers: Optional[Dict[str, str]] = None
        self.captured_url: Optional[str] = None

    def __enter__(self) -> "DummyClient":
        return self

    def __exit__(self, exc_type, exc, tb) -> bool:
        return False

    def get(self, url: str, headers: Optional[Dict[str, str]] = None) -> DummyResponse:
        if self.exception:
            raise self.exception
        self.captured_headers = headers
        self.captured_url = url
        return self.response


@pytest.fixture
def stub_httpx(monkeypatch):
    def _factory(response: DummyResponse, exception: Optional[Exception] = None):
        created_clients: list[DummyClient] = []

        def _client_ctor(*, timeout: float):
            client = DummyClient(response=response, exception=exception, timeout=timeout)
            created_clients.append(client)
            return client

        monkeypatch.setattr(httpx, "Client", _client_ctor)
        return created_clients

    return _factory


def _make_vmess_uri(name: str) -> str:
    payload = {
        "v": "2",
        "ps": name,
        "add": f"{name}.example.com",
        "port": "443",
        "aid": "0",
        "type": "none",
        "net": "tcp",
        "host": "",
        "tls": "tls",
        "id": "123e4567-e89b-12d3-a456-426614174000",
    }
    encoded = base64.urlsafe_b64encode(json.dumps(payload, ensure_ascii=False).encode("utf-8")).decode("utf-8")
    return f"vmess://{encoded}"


def test_fetch_subscription_success(monkeypatch, stub_httpx):
    response = DummyResponse("  mock-content  ", 200, "https://example.com/sub")
    clients = stub_httpx(response)

    body = fetch_subscription("https://example.com/sub", headers={"X-Token": "abc"}, timeout=5.0)

    assert body == "mock-content"
    assert clients[0].captured_url == "https://example.com/sub"
    assert clients[0].captured_headers == {"X-Token": "abc"}
    assert clients[0].timeout == 5.0


def test_fetch_subscription_http_error(monkeypatch, stub_httpx):
    response = DummyResponse("", 404, "https://example.com/404")
    stub_httpx(response)

    with pytest.raises(SubscriptionFetchError):
        fetch_subscription("https://example.com/404")


def test_fetch_subscription_timeout(monkeypatch, stub_httpx):
    response = DummyResponse("", 200, "https://example.com/sub")
    stub_httpx(response, exception=httpx.TimeoutException("timeout"))

    with pytest.raises(SubscriptionFetchError):
        fetch_subscription("https://example.com/sub")


def test_fetch_subscription_empty_body(monkeypatch, stub_httpx):
    response = DummyResponse("   \n\t  ", 200, "https://example.com/sub")
    stub_httpx(response)

    with pytest.raises(SubscriptionFetchError):
        fetch_subscription("https://example.com/sub")


def test_parse_subscription_base64_vmess():
    vmess_lines = "\n".join([
        _make_vmess_uri("美国01"),
        _make_vmess_uri("日本02"),
    ])
    encoded_subscription = base64.urlsafe_b64encode(vmess_lines.encode("utf-8")).decode("utf-8")

    nodes = parse_subscription(encoded_subscription)

    assert [node.name for node in nodes] == ["美国01", "日本02"]
    assert nodes[0].uri.startswith("vmess://")


def test_parse_subscription_plain_text():
    vmess_line = _make_vmess_uri("香港VIP")
    trojan_line = "trojan://password@trojan.example.com:443?allowInsecure=1#Trojan节点"

    payload = f"{vmess_line}\n{trojan_line}\n"
    nodes = parse_subscription(payload)

    assert nodes[0].name == "香港VIP"
    assert nodes[1].name == trojan_line


def test_parse_subscription_invalid() -> None:
    with pytest.raises(SubscriptionParseError):
        parse_subscription("")


def test_parse_subscription_missing_name_fallback():
    raw = {
        "v": "2",
        "add": "fallback.example.com",
        "port": "8443",
    }
    encoded = base64.urlsafe_b64encode(json.dumps(raw).encode("utf-8")).decode("utf-8")
    vmess_line = f"vmess://{encoded}"

    nodes = parse_subscription(vmess_line)

    assert nodes[0].name == "fallback.example.com:8443"
