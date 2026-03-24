from __future__ import annotations

import pytest
from apisentinel.config import load_config
from apisentinel.security import SecurityError

from tests.helpers import minimal_config_dict, write_config


def test_loads_valid_config(tmp_path):
    p = write_config(tmp_path / "c.json", minimal_config_dict())
    cfg = load_config(p)
    assert cfg.version == 1
    assert len(cfg.endpoints) == 1
    assert cfg.endpoints[0].url == "https://example.com/health"
    assert cfg.dashboard.port == 8765


def test_rejects_bad_json(tmp_path):
    p = tmp_path / "bad.json"
    p.write_text("{not json", encoding="utf-8")
    with pytest.raises(SecurityError, match="not valid JSON"):
        load_config(p)


def test_rejects_file_url(tmp_path):
    data = minimal_config_dict()
    data["endpoints"][0]["url"] = "file:///etc/passwd"
    p = write_config(tmp_path / "c.json", data)
    with pytest.raises(SecurityError, match="http or https"):
        load_config(p)


def test_rejects_credentials_in_url(tmp_path):
    data = minimal_config_dict()
    data["endpoints"][0]["url"] = "https://user:pass@example.com/"
    p = write_config(tmp_path / "c.json", data)
    with pytest.raises(SecurityError, match="credentials"):
        load_config(p)


def test_rejects_authorization_header(tmp_path):
    data = minimal_config_dict()
    data["endpoints"][0]["headers"] = {"Authorization": "Bearer x"}
    p = write_config(tmp_path / "c.json", data)
    with pytest.raises(SecurityError, match="sensitive headers"):
        load_config(p)


def test_rejects_invalid_json_schema(tmp_path):
    data = minimal_config_dict()
    data["defaults"]["json_schema"] = {"type": "bogus"}
    p = write_config(tmp_path / "c.json", data)
    with pytest.raises(SecurityError, match="json_schema"):
        load_config(p)


def test_accepts_valid_json_schema(tmp_path):
    data = minimal_config_dict()
    data["defaults"]["json_schema"] = {
        "type": "object",
        "properties": {"ok": {"type": "boolean"}},
        "required": ["ok"],
    }
    p = write_config(tmp_path / "c.json", data)
    cfg = load_config(p)
    assert cfg.defaults.json_schema is not None
