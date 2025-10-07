from __future__ import annotations

from typing import Mapping, MutableMapping, Optional

import httpx

from ..errors import SubscriptionFetchError

DEFAULT_TIMEOUT = 15.0


def _merge_headers(headers: Optional[Mapping[str, str]]) -> Optional[MutableMapping[str, str]]:
    if headers is None:
        return None
    # httpx expects a mutable mapping for later mutation; copy defensively
    return {str(key): str(value) for key, value in headers.items()}


def fetch_subscription(
    url: str,
    headers: Optional[Mapping[str, str]] = None,
    timeout: float = DEFAULT_TIMEOUT,
) -> str:
    """Fetch subscription content from remote server.

    Args:
        url: Subscription endpoint.
        headers: Optional HTTP headers.
        timeout: Request timeout in seconds.

    Returns:
        Raw response body (whitespace trimmed).

    Raises:
        SubscriptionFetchError: On network issues, HTTP errors, or empty body.
    """

    try:
        client_headers = _merge_headers(headers)
        with httpx.Client(timeout=timeout) as client:
            response = client.get(url, headers=client_headers)
            response.raise_for_status()
    except httpx.TimeoutException as exc:
        raise SubscriptionFetchError(f"请求订阅链接超时: {url}") from exc
    except httpx.HTTPStatusError as exc:
        raise SubscriptionFetchError(
            f"订阅链接返回异常状态码 {exc.response.status_code}: {url}"
        ) from exc
    except httpx.HTTPError as exc:
        raise SubscriptionFetchError(f"获取订阅链接失败: {url}") from exc

    body = response.text.strip()
    if not body:
        raise SubscriptionFetchError(f"订阅链接返回空内容: {url}")

    return body
