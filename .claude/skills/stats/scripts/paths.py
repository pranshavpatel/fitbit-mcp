"""Where Oomph keeps your data, and its environment settings, with the names from before the rename
(~/.fitbit-mcp, FITBIT_MCP_*, FITDASH_*) still honoured so an existing setup keeps working."""
from __future__ import annotations

import os
from pathlib import Path


def env(name: str, default: str = "") -> str:
    """OOMPH_<name>, else the pre-rename FITBIT_MCP_<name> or FITDASH_<name>, else the default."""
    return (os.environ.get("OOMPH_" + name) or os.environ.get("FITBIT_MCP_" + name)
            or os.environ.get("FITDASH_" + name) or default)


def data_home() -> Path:
    """$OOMPH_HOME, else ~/.oomph; an existing ~/.fitbit-mcp is used in place (never moved) until
    ~/.oomph has a database of its own (the same rule as the server's config.default_home)."""
    home = os.environ.get("OOMPH_HOME") or os.environ.get("FITBIT_MCP_HOME")   # the server's names only
    if home:
        return Path(home).expanduser()
    new, old = Path("~/.oomph").expanduser(), Path("~/.fitbit-mcp").expanduser()
    return old if old.is_dir() and not (new / "fitbit.sqlite3").exists() else new


def retire_legacy_agent(label: str) -> None:
    """Stop and remove the pre-rename launchd agent (com.fitdash.*) that `label` replaces, so the old
    and new agents never both run (the old phone-app server would hold the port)."""
    import subprocess
    old = label.replace("com.oomph.", "com.fitdash.", 1)
    subprocess.run(["launchctl", "bootout", "gui/{}/{}".format(os.getuid(), old)], capture_output=True)
    (Path.home() / "Library" / "LaunchAgents" / (old + ".plist")).unlink(missing_ok=True)
