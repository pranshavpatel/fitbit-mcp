"""Rename compatibility for the dashboard: ~/.fitbit-mcp and FITBIT_MCP_* keep working, and installing
an agent retires its pre-rename com.fitdash.* twin."""
from __future__ import annotations

import subprocess

import paths


def test_data_home_prefers_an_existing_old_folder_until_dot_oomph_exists(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.delenv("OOMPH_HOME", raising=False)
    monkeypatch.delenv("FITBIT_MCP_HOME", raising=False)
    assert paths.data_home() == tmp_path / ".oomph"
    (tmp_path / ".fitbit-mcp").mkdir()
    assert paths.data_home() == tmp_path / ".fitbit-mcp"
    (tmp_path / ".oomph").mkdir()
    assert paths.data_home() == tmp_path / ".oomph"
    monkeypatch.setenv("FITBIT_MCP_HOME", str(tmp_path / "x"))
    assert paths.data_home() == tmp_path / "x"


def test_retiring_the_old_agent_stops_and_removes_it(tmp_path, monkeypatch):
    monkeypatch.setattr(paths.Path, "home", classmethod(lambda cls: tmp_path))
    calls = []
    monkeypatch.setattr(subprocess, "run", lambda args, **k: calls.append(args))
    old = tmp_path / "Library" / "LaunchAgents" / "com.fitdash.coach.plist"
    old.parent.mkdir(parents=True)
    old.write_text("<plist/>")
    paths.retire_legacy_agent("com.oomph.coach")
    assert not old.exists()
    assert calls[0][:2] == ["launchctl", "bootout"] and calls[0][2].endswith("/com.fitdash.coach")
