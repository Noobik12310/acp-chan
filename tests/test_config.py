"""Tests for configuration persistence, file permissions, and private rotating logs."""
from __future__ import annotations

import json
import os
import stat
import threading
from pathlib import Path

from acp_chan import IS_WINDOWS, config


def _patch_paths(monkeypatch, tmp_path: Path) -> tuple[Path, Path]:
    cfg_dir = tmp_path / "cfg"
    cfg_file = cfg_dir / "config.json"
    log_file = tmp_path / "logs" / "acp-chan.log"
    monkeypatch.setattr(config, "CONFIG_DIR", cfg_dir)
    monkeypatch.setattr(config, "CONFIG_FILE", cfg_file)
    monkeypatch.setattr(config, "LOG_FILE", log_file)
    return cfg_file, log_file


def test_save_and_load_config_permissions_and_atomicity(monkeypatch, tmp_path: Path):
    cfg_file, _ = _patch_paths(monkeypatch, tmp_path)
    config.save_config({"model": "test-model", "mode": "safe"})

    assert cfg_file.is_file()
    leftovers = list(cfg_file.parent.glob("*.tmp"))
    assert leftovers == []
    if not IS_WINDOWS:
        assert stat.S_IMODE(cfg_file.stat().st_mode) == 0o600
        assert stat.S_IMODE(cfg_file.parent.stat().st_mode) == 0o700

    loaded = config.load_config()
    assert loaded["model"] == "test-model"
    assert loaded["mode"] == "safe"
    assert "hotkey" in loaded


def test_load_config_handles_non_dict_json(monkeypatch, tmp_path: Path):
    cfg_file, _ = _patch_paths(monkeypatch, tmp_path)
    cfg_file.parent.mkdir(parents=True, exist_ok=True)
    cfg_file.write_text('["not", "an", "object"]', encoding="utf-8")

    loaded = config.load_config()
    assert loaded["mode"] == config.DEFAULT_CONFIG["mode"]


def test_update_config_is_thread_safe(monkeypatch, tmp_path: Path):
    cfg_file, _ = _patch_paths(monkeypatch, tmp_path)
    config.save_config(dict(config.DEFAULT_CONFIG))

    errors: list[Exception] = []

    def worker(i: int) -> None:
        try:
            config.update_config({f"k{i}": i})
        except Exception as e:
            errors.append(e)

    threads = [threading.Thread(target=worker, args=(i,)) for i in range(12)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert errors == []
    data = json.loads(cfg_file.read_text(encoding="utf-8"))
    for i in range(12):
        assert data[f"k{i}"] == i


def test_private_rotating_log_handler_permissions(tmp_path: Path):
    log_path = tmp_path / "private.log"
    handler = config._PrivateRotatingFileHandler(log_path, maxBytes=4096, backupCount=1, encoding="utf-8")
    try:
        assert log_path.is_file()
        if not IS_WINDOWS:
            assert stat.S_IMODE(os.stat(log_path).st_mode) == 0o600
    finally:
        handler.close()


def test_load_config_migrates_legacy_agy_chan_config(monkeypatch, tmp_path: Path):
    legacy_dir = tmp_path / "agy-chan"
    legacy_dir.mkdir()
    (legacy_dir / "config.json").write_text(json.dumps({"mascot": "codex", "mode": "ask"}), encoding="utf-8")

    new_dir = tmp_path / "acp-chan"
    new_file = new_dir / "config.json"
    monkeypatch.setattr(config, "CONFIG_DIR", new_dir)
    monkeypatch.setattr(config, "CONFIG_FILE", new_file)

    loaded = config.load_config()
    assert loaded["mascot"] == "codex"
    assert loaded["mode"] == "ask"
    assert new_file.is_file()


def test_default_config_disables_auto_update_and_lock_file_prefers_runtime_dir(tmp_path: Path):
    assert config.DEFAULT_CONFIG["auto_update"] is False
    assert config.DEFAULT_CONFIG["model"] == ""
    if not IS_WINDOWS:
        rt = tmp_path / "runtime"
        rt.mkdir()
        cfg_dir = tmp_path / "cfg"
        assert (
            config._default_lock_file(is_windows=False, server_name="srv", config_dir=cfg_dir, runtime_dir=str(rt))
            == rt / "srv.lock"
        )
        assert (
            config._default_lock_file(is_windows=False, server_name="srv", config_dir=cfg_dir, runtime_dir="")
            == cfg_dir / "srv.lock"
        )


def test_resolve_data_dir_prefers_repo_then_bundled_data(tmp_path: Path):
    from acp_chan import resolve_data_dir

    repo = tmp_path / "repo"
    pkg = tmp_path / "site" / "acp_chan"
    repo_sprites = repo / "sprites"
    bundled_sprites = pkg / "_data" / "sprites"
    bundled_sprites.mkdir(parents=True)

    # Falls back to bundled `_data/` when repo dir does not exist
    assert resolve_data_dir("sprites", root_dir=repo, package_dir=pkg) == bundled_sprites

    # Prefers repo root dir when both exist
    repo_sprites.mkdir(parents=True)
    assert resolve_data_dir("sprites", root_dir=repo, package_dir=pkg) == repo_sprites

    # Returns repo path when neither exists
    assert resolve_data_dir("missing", root_dir=repo, package_dir=pkg) == repo / "missing"


def test_update_config_preserves_and_backs_up_corrupt_config(monkeypatch, tmp_path: Path):
    cfg_file, _ = _patch_paths(monkeypatch, tmp_path)
    cfg_file.parent.mkdir(parents=True, exist_ok=True)
    raw = '{"cwd": "/home/me/proj", "custom_agents": [{"id":"x"}],}'
    cfg_file.write_text(raw, encoding="utf-8")

    updated = config.update_config({"mascot": "claude"})
    assert updated["mascot"] == "claude"
    assert cfg_file.read_text(encoding="utf-8") == raw

    bak = cfg_file.with_name("config.json.bak")
    assert bak.is_file()
    assert bak.read_text(encoding="utf-8") == raw
    if not IS_WINDOWS:
        assert stat.S_IMODE(bak.stat().st_mode) == 0o600
