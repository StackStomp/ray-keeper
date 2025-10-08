from __future__ import annotations

import json
import logging
from pathlib import Path

import pytest

from ray_keeper.config import ConfigurationError, LoopConfig, WebConfig, load_config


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


def test_load_config_log_defaults(tmp_path):
    config_path = tmp_path / "config.json"
    payload = {
        "subscription": {"url": "https://example.com/sub"},
        "selection": {"name": "节点"},
        "output": {"path": "./out.json"},
        "log": {"path": "./logs/app.log"},
    }
    _write(config_path, payload)

    cfg = load_config(config_path)

    assert cfg.log is not None
    assert cfg.log.path == (tmp_path / "logs/app.log").resolve()
    assert cfg.log.level == logging.INFO
    assert cfg.log.max_size == 10 * 1024 * 1024
    assert cfg.log.backup_count == 5


def test_load_config_log_custom_values(tmp_path):
    config_path = tmp_path / "config.json"
    payload = {
        "subscription": {"url": "https://example.com/sub"},
        "selection": {"name": "节点"},
        "output": {"path": "./out.json"},
        "log": {
            "path": "./logs/app.log",
            "level": "debug",
            "max_size": "1.5MB",
            "backup_count": 3,
        },
    }
    _write(config_path, payload)

    cfg = load_config(config_path)

    assert cfg.log is not None
    assert cfg.log.level == logging.DEBUG
    assert cfg.log.max_size == 1572864
    assert cfg.log.backup_count == 3


@pytest.mark.parametrize(
    "payload,message",
    [
        (
            {
                "log": {"path": "./logs/app.log", "max_size": "abc"},
            },
            "log.max_size",
        ),
        (
            {
                "log": {"path": "./logs/app.log", "level": "verbose"},
            },
            "log.level",
        ),
        (
            {
                "log": {"path": "./logs/app.log", "backup_count": 0},
            },
            "log.backup_count",
        ),
    ],
)
def test_load_config_log_validation_errors(tmp_path, payload, message):
    config_path = tmp_path / "config.json"
    base = {
        "subscription": {"url": "https://example.com/sub"},
        "selection": {"name": "节点"},
        "output": {"path": "./out.json"},
    }

    merged = base | payload
    _write(config_path, merged)

    with pytest.raises(ConfigurationError) as exc:
        load_config(config_path)

    assert message in str(exc.value)


def test_load_config_loop_web(tmp_path):
    config_path = tmp_path / "config.json"
    payload = {
        "subscription": {"url": "https://example.com/sub"},
        "selection": {"name": "节点"},
        "output": {"path": "./out.json"},
        "loop": {
            "interval_minutes": 2,
            "web": {
                "host": "0.0.0.0",
                "port": 9000,
            },
        },
    }
    _write(config_path, payload)

    cfg = load_config(config_path)

    assert cfg.loop is not None
    assert isinstance(cfg.loop, LoopConfig)
    assert cfg.loop.web is not None
    assert isinstance(cfg.loop.web, WebConfig)
    assert cfg.loop.web.host == "0.0.0.0"
    assert cfg.loop.web.port == 9000


@pytest.mark.parametrize(
    "payload,message",
    [
        (
            {
                "loop": {
                    "interval_minutes": 1,
                    "web": {"port": "bad"},
                }
            },
            "loop.web.port",
        ),
        (
            {
                "loop": {
                    "interval_minutes": 1,
                    "web": {"host": "", "port": 8000},
                }
            },
            "loop.web.host",
        ),
        (
            {
                "loop": {
                    "interval_minutes": 1,
                    "web": {},
                }
            },
            "loop.web.port",
        ),
    ],
)
def test_load_config_loop_web_validation(tmp_path, payload, message):
    config_path = tmp_path / "config.json"
    base = {
        "subscription": {"url": "https://example.com/sub"},
        "selection": {"name": "节点"},
        "output": {"path": "./out.json"},
    }

    merged = base | payload
    _write(config_path, merged)

    with pytest.raises(ConfigurationError) as exc:
        load_config(config_path)

    assert message in str(exc.value)
