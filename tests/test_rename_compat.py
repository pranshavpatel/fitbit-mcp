"""The project was renamed from fitbit-mcp to Oomph. An existing setup keeps working: the old data
folder is used in place until ~/.oomph has a database, and FITBIT_MCP_* settings still apply."""
from __future__ import annotations

import pytest

from oomph import config


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    for var in ("OOMPH_HOME", "FITBIT_MCP_HOME", "OOMPH_TZ", "FITBIT_MCP_TZ"):
        monkeypatch.delenv(var, raising=False)
    return tmp_path


def test_new_installs_use_dot_oomph(home):
    assert config.load_settings().home == (home / ".oomph").resolve()


def test_an_existing_fitbit_mcp_folder_is_used_in_place(home):
    (home / ".fitbit-mcp").mkdir()
    assert config.load_settings().home == (home / ".fitbit-mcp").resolve()
    (home / ".oomph" / "coaching").mkdir(parents=True)     # a stray ~/.oomph doesn't hide the old data
    (home / ".oomph" / "coaching" / "profile.md").write_text("goals")
    assert config.load_settings().home == (home / ".fitbit-mcp").resolve()
    (home / ".oomph" / "fitbit.sqlite3").touch()             # once ~/.oomph has a database, it wins
    assert config.load_settings().home == (home / ".oomph").resolve()


def test_old_environment_names_still_apply(home, monkeypatch):
    monkeypatch.setenv("FITBIT_MCP_TZ", "Europe/London")
    assert config.env("TZ") == "Europe/London"
    monkeypatch.setenv("OOMPH_TZ", "Asia/Tokyo")        # the new name wins when both are set
    assert config.env("TZ") == "Asia/Tokyo"
    monkeypatch.setenv("FITBIT_MCP_HOME", str(home / "custom"))
    assert config.load_settings().home == (home / "custom").resolve()
