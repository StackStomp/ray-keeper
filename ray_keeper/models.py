from __future__ import annotations

from dataclasses import dataclass


@dataclass(slots=True)
class SubscriptionNode:
    """Representation of a single subscription node."""

    name: str
    uri: str
