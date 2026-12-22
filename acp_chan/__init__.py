"""ACP-chan — universal floating desktop ACP client with customizable anime mascots."""
from __future__ import annotations

import sys
from pathlib import Path

APP_ID = "acp-chan"
__version__ = "0.0.5a"
IS_WINDOWS = sys.platform == "win32"
ROOT_DIR = Path(__file__).resolve().parent.parent


def resolve_data_dir(
    name: str,
    *,
    root_dir: Path | None = None,
    package_dir: Path | None = None,
) -> Path:
    """Resolve a built-in data directory from repo root or bundled package `_data/`."""
    repo_base = ROOT_DIR if root_dir is None else root_dir
    repo_path = repo_base / name
    if repo_path.is_dir():
        return repo_path
    pkg_base = Path(__file__).resolve().parent if package_dir is None else package_dir
    bundled_path = pkg_base / "_data" / name
    if bundled_path.is_dir():
        return bundled_path
    return repo_path


def main() -> int:
    from .app import main as _main

    return _main()


__all__ = ["APP_ID", "IS_WINDOWS", "ROOT_DIR", "__version__", "main", "resolve_data_dir"]
