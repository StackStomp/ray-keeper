from __future__ import annotations

import json
from pathlib import Path

import pytest

from ray_keeper.config import ConfigurationError, LoopConfig, load_config


def _write(path: Path, payload: dict) -> None:
    path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")


def test_load_config_resolves_relative_output(tmp_path):
    config_path = tmp_path / "config.json"
    payload = {
        "subscription": {
            "url": "https://example.com/sub",
            "timeout": 5,
            "headers": {"X-Test": "1"},
        },
        "selection": {"name": "节点1"},
        "output": {"path": "./out/config.json"},
        "loop": {"interval_minutes": 0.5},
        "post_command": "echo done",
    }
    _write(config_path, payload)

    cfg = load_config(config_path)

    assert cfg.subscription.url == "https://example.com/sub"
    assert cfg.subscription.timeout == pytest.approx(5.0)
    assert cfg.subscription.headers == {"X-Test": "1"}
    assert cfg.selection.name == "节点1"
    assert cfg.output.path == (tmp_path / "out/config.json").resolve()
    assert isinstance(cfg.loop, LoopConfig)
    assert cfg.loop.interval_minutes == pytest.approx(0.5)
    assert cfg.post_command == "echo done"


@pytest.mark.parametrize(
    "mutations,message",
    [
        ({"subscription": {"headers": "bad"}}, "subscription.headers 必须是对象"),
        ({"subscription": {"timeout": "bad"}}, "subscription.timeout 必须是数字"),
    ({"selection": {"name": ""}}, "selection.name 必须是非空字符串"),
    ],
)
def test_load_config_validation_errors(tmp_path, mutations, message):
    config_path = tmp_path / "config.json"
    base = {
        "subscription": {"url": "https://example.com/sub"},
        "selection": {"name": "节点"},
        "output": {"path": "./out.json"},
    }

    def merge(base_dict: dict, extra: dict) -> dict:
        result = json.loads(json.dumps(base_dict))  # deep copy
        for key, value in extra.items():
            if isinstance(value, dict) and isinstance(result.get(key), dict):
                result[key].update(value)
            else:
                result[key] = value
        return result

    payload = merge(base, mutations)
    _write(config_path, payload)

    with pytest.raises(ConfigurationError) as exc:
        load_config(config_path)

    assert message in str(exc.value)
