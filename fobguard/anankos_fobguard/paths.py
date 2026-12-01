"""Platform-specific default locations.

Linux:   /etc/anankos-fobguard/config.toml, data in /var/lib/anankos-fobguard
Windows: %ProgramData%\\Anankos\\FobGuard\\config.toml, data in ...\\FobGuard\\data
"""

from __future__ import annotations

import os
from pathlib import Path

IS_WINDOWS = os.name == "nt"


def config_dir() -> Path:
    if IS_WINDOWS:
        return Path(os.environ.get("ProgramData", r"C:\ProgramData")) / "Anankos" / "FobGuard"
    return Path("/etc/anankos-fobguard")


def default_config_path() -> str:
    return str(config_dir() / "config.toml")


def data_dir() -> Path:
    if IS_WINDOWS:
        return config_dir() / "data"
    return Path("/var/lib/anankos-fobguard")


def default_env_file(config_path: str | None = None) -> Path:
    return Path(config_path).parent / "env" if config_path else config_dir() / "env"


def load_env_file(path: str | os.PathLike) -> int:
    """Load KEY=VALUE lines (secrets such as the dashboard token) into the
    environment without overriding variables that are already set. Used on
    Windows, where scheduled tasks have no EnvironmentFile= like systemd."""
    p = Path(path)
    if not p.is_file():
        return 0
    n = 0
    for line in p.read_text(encoding="utf-8-sig").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        k, v = k.strip(), v.strip().strip('"').strip("'")
        if k and k not in os.environ:
            os.environ[k] = v
            n += 1
    return n


def split_command(cmd: str) -> list[str] | str:
    """Split a configured command for subprocess without a shell.
    POSIX: shell-style quoting. Windows: pass the string through; CreateProcess
    parses it (still no shell involved)."""
    if IS_WINDOWS:
        return cmd.strip()
    import shlex

    return shlex.split(cmd)


def is_admin() -> bool:
    if IS_WINDOWS:
        try:
            import ctypes

            return bool(ctypes.windll.shell32.IsUserAnAdmin())  # type: ignore[attr-defined]
        except Exception:
            return False
    return hasattr(os, "geteuid") and os.geteuid() == 0
