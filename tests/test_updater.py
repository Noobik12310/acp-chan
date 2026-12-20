"""Tests for git-based auto-update checker, applier, and Windows updater script."""
from __future__ import annotations

import subprocess
from pathlib import Path

from acp_chan import ROOT_DIR
from acp_chan.updater import AutoUpdater, UpdateCheckResult, apply_update, check_for_updates
from tests.conftest import wait_until


def _git(cwd: Path, *args: str) -> str:
    res = subprocess.run(
        ["git", *args],
        cwd=str(cwd),
        check=True,
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    return res.stdout.strip()


def _init_bare_and_clone(tmp_path: Path) -> tuple[Path, Path, Path]:
    bare = tmp_path / "remote.git"
    work = tmp_path / "upstream"
    clone = tmp_path / "local"

    _git(tmp_path, "init", "--bare", "--initial-branch=main", str(bare))
    _git(tmp_path, "clone", str(bare), str(work))
    _git(work, "config", "user.name", "Test User")
    _git(work, "config", "user.email", "test@example.com")
    _git(work, "checkout", "-B", "main")
    (work / "README.md").write_text("v1\n", encoding="utf-8")
    _git(work, "add", "README.md")
    _git(work, "commit", "-m", "initial commit")
    _git(work, "push", "-u", "origin", "main")

    _git(tmp_path, "clone", "-b", "main", str(bare), str(clone))
    _git(clone, "config", "user.name", "Test User")
    _git(clone, "config", "user.email", "test@example.com")
    return bare, work, clone


def test_check_for_updates_up_to_date(tmp_path: Path):
    _, _, clone = _init_bare_and_clone(tmp_path)
    res = check_for_updates(clone, branch="main")
    assert res.status == "up_to_date"
    assert res.behind_count == 0
    assert res.current_branch == "main"


def test_check_and_apply_update_fast_forward(tmp_path: Path):
    _, work, clone = _init_bare_and_clone(tmp_path)
    (work / "README.md").write_text("v2\n", encoding="utf-8")
    _git(work, "add", "README.md")
    _git(work, "commit", "-m", "feat: v2 release")
    _git(work, "push", "origin", "main")

    res = check_for_updates(clone, branch="main")
    assert res.status == "update_available"
    assert res.behind_count == 1
    assert "feat: v2 release" in res.summary

    ok, msg = apply_update(clone, branch="main")
    assert ok is True
    assert msg.startswith("Updated to ")
    assert (clone / "README.md").read_text(encoding="utf-8") == "v2\n"

    after = check_for_updates(clone, branch="main")
    assert after.status == "up_to_date"


def test_check_and_apply_skips_dirty_tree(tmp_path: Path):
    _, work, clone = _init_bare_and_clone(tmp_path)
    (work / "README.md").write_text("v2\n", encoding="utf-8")
    _git(work, "add", "README.md")
    _git(work, "commit", "-m", "upstream change")
    _git(work, "push", "origin", "main")

    (clone / "README.md").write_text("local dirty edit\n", encoding="utf-8")

    res = check_for_updates(clone, branch="main")
    assert res.status == "dirty"
    assert res.behind_count == 1

    ok, msg = apply_update(clone, branch="main")
    assert ok is False
    assert "uncommitted" in msg.lower()
    assert (clone / "README.md").read_text(encoding="utf-8") == "local dirty edit\n"


def test_check_for_updates_skips_wrong_branch(tmp_path: Path):
    _, _, clone = _init_bare_and_clone(tmp_path)
    _git(clone, "checkout", "-b", "dev")
    res = check_for_updates(clone, branch="main")
    assert res.status == "wrong_branch"
    assert res.current_branch == "dev"
    assert res.target_branch == "main"


def test_check_for_updates_rejects_unsafe_ref_names(tmp_path: Path):
    for bad in ("--upload-pack=evil", "../main", "main;id", ""):
        res = check_for_updates(tmp_path, branch=bad)
        assert res.status == "error"
        ok, _ = apply_update(tmp_path, branch=bad)
        assert ok is False
    res = check_for_updates(tmp_path, remote="--evil")
    assert res.status == "error"


def test_check_for_updates_non_git_dir(tmp_path: Path):
    res = check_for_updates(tmp_path, branch="main")
    assert res.status == "not_git"


def test_auto_updater_emits_signals_offscreen(qapp, tmp_path: Path):
    _, work, clone = _init_bare_and_clone(tmp_path)
    (work / "README.md").write_text("v2\n", encoding="utf-8")
    _git(work, "add", "README.md")
    _git(work, "commit", "-m", "v2")
    _git(work, "push", "origin", "main")

    updater = AutoUpdater({"auto_update": True, "update_branch": "main"}, repo_dir=clone)
    checks: list[tuple[UpdateCheckResult, bool]] = []
    applied: list[str] = []
    failed: list[tuple[str, bool]] = []

    updater.check_finished.connect(lambda res, manual: checks.append((res, manual)))
    updater.update_applied.connect(applied.append)
    updater.update_failed.connect(lambda err, manual: failed.append((err, manual)))

    assert updater.check_async(manual=True, auto_apply=True) is True
    assert wait_until(qapp, lambda: len(checks) == 1 and len(applied) == 1, timeout_s=5.0)
    assert checks[0][0].status == "update_available"
    assert checks[0][1] is True
    assert failed == []
    assert (clone / "README.md").read_text(encoding="utf-8") == "v2\n"


def test_windows_update_script_exists_and_validates_branch():
    script = (ROOT_DIR / "update_windows.ps1").read_text(encoding="utf-8")
    assert '^[A-Za-z0-9._/-]+$' in script
    assert "git merge --ff-only FETCH_HEAD" in script
    assert "git status --porcelain" in script


def test_auto_updater_defaults_disabled(qapp, tmp_path: Path):
    updater = AutoUpdater({}, repo_dir=tmp_path)
    updater.start()
    assert not updater._startup_timer.isActive()
    assert not updater._interval_timer.isActive()
