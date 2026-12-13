"""One immutable version snapshot per checkout, independent of Qt."""
import os
import re
import subprocess
from dataclasses import dataclass
from functools import cache
from pathlib import Path

from core import APP_VERSION


@dataclass(frozen=True)
class VersionInfo:
    release: str
    display: str
    is_release: bool
    commit: str | None
    modified: bool
    status_text: str
    version_tags: tuple[str, ...]


def valid_release(version: str) -> bool:
    return re.fullmatch(r"(?:0|[1-9][0-9]*)(?:\.(?:0|[1-9][0-9]*)){2}", version) is not None


def _git(root, *args):
    # A parent process (e.g. a hook) may point Git at a different checkout.
    env = os.environ.copy()
    for key in ("GIT_INDEX_FILE", "GIT_COMMON_DIR"):
        env.pop(key, None)
    return subprocess.run(
        ["git", "--no-optional-locks", "--git-dir=.git", "--work-tree=.", *args],
        cwd=root, env=env,
        check=True, capture_output=True, text=True, timeout=1,
    ).stdout.strip()


def current_version(repo_root=None) -> VersionInfo:
    root = Path(repo_root).resolve() if repo_root is not None else Path(__file__).resolve().parents[1]
    return _snapshot(root)


@cache
def _snapshot(root):
    try:
        # Also accepts linked worktrees, but never an enclosing repository.
        if not (root / ".git").exists():
            raise FileNotFoundError
        head = _git(root, "rev-parse", "--verify", "HEAD^{commit}")
        if not re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", head):
            raise ValueError
        # --points-at matches both lightweight and peeled annotated tags.
        tags = tuple(_git(root, "tag", "--points-at", head, "--list", "v*").splitlines())
        modified = bool(_git(root, "status", "--porcelain", "-uno", "--ignore-submodules=untracked"))
        commit = head[:7]
    except Exception:
        # Version detection must never prevent startup or saving.
        commit, tags, modified = None, (), False

    release = valid_release(APP_VERSION) and f"v{APP_VERSION}" in tags and not modified
    display = APP_VERSION if release else f"{APP_VERSION}-dev"
    status = f"NPA v{display}"
    if not release:
        status += f" · {commit or 'unverified'}"
    if modified:
        status += " · modified"
    return VersionInfo(APP_VERSION, display, release, commit, modified, status, tags)
