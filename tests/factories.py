from __future__ import annotations

from pathlib import Path
from typing import Mapping

from ray_keeper.config import (
    AppConfig,
    LogConfig,
    LoopConfig,
    OutputConfig,
    SelectionConfig,
    SubscriptionConfig,
)


def build_app_config(
    *,
    url: str = "https://example.com/sub",
    timeout: float = 15.0,
    headers: Mapping[str, str] | None = None,
    selection_name: str = "节点",
    output_path: Path | None = None,
    loop: LoopConfig | None = None,
    log: LogConfig | None = None,
    post_command: str | None = None,
) -> AppConfig:
    if output_path is None:
        output_path = Path("./config.json").resolve()

    return AppConfig(
        subscription=SubscriptionConfig(
            url=url,
            timeout=timeout,
            headers=headers,
        ),
        selection=SelectionConfig(name=selection_name),
        output=OutputConfig(path=output_path),
        loop=loop,
        log=log,
        post_command=post_command,
    )
