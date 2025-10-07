from __future__ import annotations

from dataclasses import dataclass
from typing import Optional


@dataclass(slots=True)
class SubscriptionNode:
    """Representation of a single subscription node."""

    protocol: str
    uri: str
    password: Optional[str]
    host: Optional[str]
    port: Optional[int]
    sni: Optional[str]
    remark: Optional[str]
