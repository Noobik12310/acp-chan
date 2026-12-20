"""Safe git-based update checker, fast-forward applier, and relaunch helper."""
from __future__ import annotations

import hashlib
import logging
import os
import re
import subprocess
import sys
import threading
from dataclasses import dataclass
from pathlib import Path

from PyQt6.QtCore import QObject, QTimer, pyqtSignal

from . import IS_WINDOWS, ROOT_DIR

log = logging.getLogger(__name__)

_SAFE_REF_RE = re.compile(r"^[A-Za-z0-9._/-]+$")
_RELAUNCH_HELPER = (
    "import subprocess, sys, time\n"
    "delay, launcher, entry, workdir = float(sys.argv[1]), sys.argv[2], sys.argv[3], sys.argv[4]\n"
    "time.sleep(delay)\n"
    "kw = {'cwd': workdir, 'stdin': subprocess.DEVNULL, 'stdout': subprocess.DEVNULL, 'stderr': subprocess.DEVNULL}\n"
    "if sys.platform == 'win32':\n"
    "    kw['creationflags'] = getattr(subprocess, 'CREATE_NO_WINDOW', 0) | getattr(subprocess, 'DETACHED_PROCESS', 0) | getattr(subprocess, 'CREATE_NEW_PROCESS_GROUP', 0)\n"
    "else:\n"
    "    kw['start_new_session'] = True\n"
    "subprocess.Popen([launcher, entry], **kw)\n"
)


def _is_safe_ref(name: str) -> bool:
    """Return True if git ref/remote name contains only safe characters and no option/path tricks."""
    if not name or name.startswith(("-", "/")) or name.endswith("/") or ".." in name:
        return False
    return bool(_SAFE_REF_RE.fullmatch(name))


def _subprocess_flags() -> int:
    if IS_WINDOWS:
        return getattr(subprocess, "CREATE_NO_WINDOW", 0)
    return 0


def _run_git(args: list[str], cwd: Path, timeout: float = 25.0) -> subprocess.CompletedProcess[str]:
    env = dict(os.environ)
    env["GIT_TERMINAL_PROMPT"] = "0"
    kw: dict = {
        "cwd": str(cwd),
        "capture_output": True,
        "text": True,
        "encoding": "utf-8",
        "errors": "replace",
        "timeout": timeout,
        "env": env,
    }
    flags = _subprocess_flags()
    if flags:
        kw["creationflags"] = flags
    return subprocess.run(["git", *args], **kw)


def _file_sha256(path: Path) -> str:
    if not path.is_file():
        return ""
    return hashlib.sha256(path.read_bytes()).hexdigest()


@dataclass(frozen=True)
class UpdateCheckResult:
    """Result of checking a local git checkout against its remote tracking branch."""

    status: str  # up_to_date | update_available | dirty | not_git | wrong_branch | error
    local_sha: str = ""
    remote_sha: str = ""
    behind_count: int = 0
    current_branch: str = ""
    target_branch: str = "main"
    summary: str = ""
    error: str = ""


def check_for_updates(
    repo_dir: Path = ROOT_DIR,
    branch: str = "main",
    remote: str = "origin",
) -> UpdateCheckResult:
    """Check whether `repo_dir` on `branch` can fast-forward to `remote/branch`."""
    if not _is_safe_ref(branch) or not _is_safe_ref(remote):
        return UpdateCheckResult(status="error", target_branch=branch, error="Unsafe git branch or remote name.")
    if not (repo_dir / ".git").exists():
        return UpdateCheckResult(status="not_git", target_branch=branch, summary="Not a git checkout.")

    try:
        br = _run_git(["rev-parse", "--abbrev-ref", "HEAD"], repo_dir, timeout=10.0)
        if br.returncode != 0:
            return UpdateCheckResult(status="error", target_branch=branch, error=br.stderr.strip() or "git rev-parse failed")
        current_branch = br.stdout.strip()
        if current_branch != branch:
            return UpdateCheckResult(
                status="wrong_branch",
                current_branch=current_branch,
                target_branch=branch,
                summary=f"On branch '{current_branch}' (auto-update tracks '{branch}')",
            )

        fetch = _run_git(["fetch", "--quiet", remote, branch], repo_dir, timeout=25.0)
        if fetch.returncode != 0:
            return UpdateCheckResult(
                status="error",
                current_branch=current_branch,
                target_branch=branch,
                error=fetch.stderr.strip() or f"git fetch {remote}/{branch} failed",
            )

        local_res = _run_git(["rev-parse", "HEAD"], repo_dir, timeout=10.0)
        remote_res = _run_git(["rev-parse", "FETCH_HEAD"], repo_dir, timeout=10.0)
        cnt_res = _run_git(["rev-list", "--count", "HEAD..FETCH_HEAD"], repo_dir, timeout=10.0)
        if local_res.returncode != 0 or remote_res.returncode != 0 or cnt_res.returncode != 0:
            return UpdateCheckResult(
                status="error",
                current_branch=current_branch,
                target_branch=branch,
                error="Failed to compare local and remote commits.",
            )

        local_sha = local_res.stdout.strip()
        remote_sha = remote_res.stdout.strip()
        behind_count = int(cnt_res.stdout.strip() or "0")
        if behind_count <= 0:
            return UpdateCheckResult(
                status="up_to_date",
                local_sha=local_sha,
                remote_sha=remote_sha,
                current_branch=current_branch,
                target_branch=branch,
            )

        st = _run_git(["status", "--porcelain"], repo_dir, timeout=10.0)
        if st.returncode != 0 or st.stdout.strip():
            return UpdateCheckResult(
                status="dirty",
                local_sha=local_sha,
                remote_sha=remote_sha,
                behind_count=behind_count,
                current_branch=current_branch,
                target_branch=branch,
                summary="Local uncommitted changes present",
            )

        log_res = _run_git(["log", "-1", "--format=%h %s", "FETCH_HEAD"], repo_dir, timeout=10.0)
        summary = log_res.stdout.strip() if log_res.returncode == 0 else ""
        return UpdateCheckResult(
            status="update_available",
            local_sha=local_sha,
            remote_sha=remote_sha,
            behind_count=behind_count,
            current_branch=current_branch,
            target_branch=branch,
            summary=summary,
        )
    except FileNotFoundError:
        return UpdateCheckResult(status="error", target_branch=branch, error="git executable not found in PATH.")
    except subprocess.TimeoutExpired:
        return UpdateCheckResult(status="error", target_branch=branch, error="git update check timed out.")
    except Exception as e:
        return UpdateCheckResult(status="error", target_branch=branch, error=str(e))


def apply_update(
    repo_dir: Path = ROOT_DIR,
    branch: str = "main",
    remote: str = "origin",
    python_exe: str | None = None,
) -> tuple[bool, str]:
    """Fast-forward `repo_dir` on `branch` to `remote/branch` and update requirements if needed."""
    if not _is_safe_ref(branch) or not _is_safe_ref(remote):
        return False, "Unsafe git branch or remote name."
    if not (repo_dir / ".git").exists():
        return False, "Not a git checkout."

    try:
        br = _run_git(["rev-parse", "--abbrev-ref", "HEAD"], repo_dir, timeout=10.0)
        if br.returncode != 0 or br.stdout.strip() != branch:
            cur = br.stdout.strip() if br.returncode == 0 else "unknown"
            return False, f"On branch '{cur}' instead of '{branch}'."

        st = _run_git(["status", "--porcelain"], repo_dir, timeout=10.0)
        if st.returncode != 0 or st.stdout.strip():
            return False, "Working tree has uncommitted changes."

        req_file = repo_dir / "requirements.txt"
        req_before = _file_sha256(req_file)

        fetch = _run_git(["fetch", "--quiet", remote, branch], repo_dir, timeout=25.0)
        if fetch.returncode != 0:
            return False, fetch.stderr.strip() or f"git fetch {remote}/{branch} failed."

        merge = _run_git(["merge", "--ff-only", "FETCH_HEAD"], repo_dir, timeout=25.0)
        if merge.returncode != 0:
            return False, merge.stderr.strip() or "Fast-forward merge failed."

        req_after = _file_sha256(req_file)
        if req_after and req_after != req_before:
            exe = python_exe or sys.executable
            kw: dict = {
                "cwd": str(repo_dir),
                "capture_output": True,
                "text": True,
                "encoding": "utf-8",
                "errors": "replace",
                "timeout": 180.0,
            }
            flags = _subprocess_flags()
            if flags:
                kw["creationflags"] = flags
            use_user = not (python_exe is None and sys.prefix != getattr(sys, "base_prefix", sys.prefix))
            pip_cmd = [exe, "-m", "pip", "install", *(["--user"] if use_user else []), "-r", str(req_file)]
            pip = subprocess.run(pip_cmd, **kw)
            if pip.returncode != 0:
                log.warning("pip install after update failed: %s", pip.stderr.strip())
                return False, "Updated repository, but pip install failed."

        head = _run_git(["rev-parse", "--short", "HEAD"], repo_dir, timeout=10.0)
        sha = head.stdout.strip() if head.returncode == 0 else ""
        return True, f"Updated to {sha}" if sha else "Updated"
    except FileNotFoundError:
        return False, "git executable not found in PATH."
    except subprocess.TimeoutExpired:
        return False, "git update timed out."
    except Exception as e:
        return False, str(e)


def spawn_relaunch(repo_dir: Path = ROOT_DIR, delay_s: float = 1.5) -> bool:
    """Spawn a detached helper that waits briefly and relaunches ACP-chan."""
    exe = Path(sys.executable)
    if IS_WINDOWS:
        pythonw = exe.with_name("pythonw.exe")
        launcher = str(pythonw if pythonw.exists() else exe)
        pyw = (repo_dir / "acp_chan.pyw").resolve()
        entry = str(pyw if pyw.exists() else (repo_dir / "acp_chan.py").resolve())
    else:
        launcher = str(exe)
        entry = str((repo_dir / "acp_chan.py").resolve())

    kw: dict = {
        "cwd": str(repo_dir),
        "stdin": subprocess.DEVNULL,
        "stdout": subprocess.DEVNULL,
        "stderr": subprocess.DEVNULL,
    }
    if IS_WINDOWS:
        kw["creationflags"] = (
            getattr(subprocess, "CREATE_NO_WINDOW", 0)
            | getattr(subprocess, "DETACHED_PROCESS", 0)
            | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
        )
    else:
        kw["start_new_session"] = True

    try:
        subprocess.Popen([launcher, "-c", _RELAUNCH_HELPER, str(delay_s), launcher, entry, str(repo_dir)], **kw)
        return True
    except Exception as e:
        log.error("Failed to spawn relaunch helper: %s", e)
        return False


class AutoUpdater(QObject):
    """Background periodic update checker and safe fast-forward applier."""

    check_finished = pyqtSignal(object, bool)
    update_applied = pyqtSignal(str)
    update_failed = pyqtSignal(str, bool)

    def __init__(
        self,
        cfg: dict,
        *,
        repo_dir: Path = ROOT_DIR,
        startup_delay_ms: int = 15_000,
        interval_ms: int = 6 * 3600 * 1000,
    ):
        super().__init__()
        self._repo_dir = repo_dir
        self._startup_delay_ms = startup_delay_ms
        self._busy_lock = threading.Lock()
        self._busy = False
        self._enabled = bool(cfg.get("auto_update", False))
        self._branch = str(cfg.get("update_branch") or "main")

        self._startup_timer = QTimer(self)
        self._startup_timer.setSingleShot(True)
        self._startup_timer.timeout.connect(self._on_scheduled_check)

        self._interval_timer = QTimer(self)
        self._interval_timer.setInterval(interval_ms)
        self._interval_timer.timeout.connect(self._on_scheduled_check)

    def start(self) -> None:
        if self._enabled:
            self._startup_timer.start(self._startup_delay_ms)
            self._interval_timer.start()

    def stop(self) -> None:
        self._startup_timer.stop()
        self._interval_timer.stop()

    def set_enabled(self, enabled: bool) -> None:
        self._enabled = bool(enabled)
        if self._enabled:
            self._interval_timer.start()
        else:
            self.stop()

    def _on_scheduled_check(self) -> None:
        if self._enabled:
            self.check_async(manual=False, auto_apply=False)

    def check_async(self, *, manual: bool = False, auto_apply: bool = False) -> bool:
        with self._busy_lock:
            if self._busy:
                return False
            self._busy = True

        def work() -> None:
            try:
                res = check_for_updates(self._repo_dir, branch=self._branch)
                self.check_finished.emit(res, manual)
                if auto_apply and res.status == "update_available":
                    ok, msg = apply_update(self._repo_dir, branch=self._branch)
                    if ok:
                        self.update_applied.emit(msg)
                    else:
                        self.update_failed.emit(msg, manual)
            finally:
                with self._busy_lock:
                    self._busy = False

        threading.Thread(target=work, daemon=True).start()
        return True

    def apply_async(self, *, manual: bool = True) -> bool:
        with self._busy_lock:
            if self._busy:
                return False
            self._busy = True

        def work() -> None:
            try:
                ok, msg = apply_update(self._repo_dir, branch=self._branch)
                if ok:
                    self.update_applied.emit(msg)
                else:
                    self.update_failed.emit(msg, manual)
            finally:
                with self._busy_lock:
                    self._busy = False

        threading.Thread(target=work, daemon=True).start()
        return True
