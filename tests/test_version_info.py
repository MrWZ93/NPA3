"""Exercise startup and the release check against isolated Git checkouts."""
import shutil
import subprocess
import sys
from dataclasses import FrozenInstanceError
from pathlib import Path

import pytest

from core import APP_VERSION


def git(root, *args):
    return subprocess.check_output(
        ["git", "-c", "user.name=Test", "-c", "user.email=fixture", *args],
        cwd=root, text=True,
    ).strip()


@pytest.fixture
def repo(tmp_path):
    root = tmp_path / "repo"
    root.mkdir()
    git(root, "init", "-b", "main")
    (root / "CHANGELOG.md").write_text(f"## {APP_VERSION}（开发中）\n", encoding="utf-8")
    git(root, "add", "CHANGELOG.md")
    git(root, "commit", "-m", "initial")
    return root


def check_version(root, *, release=False, modified=False, verified=True):
    from core.version_info import current_version

    commit = git(root, "rev-parse", "HEAD")[:7] if verified else None
    display = APP_VERSION if release else APP_VERSION + "-dev"
    expected = f"NPA v{display}"
    if not release:
        expected += f" · {commit or 'unverified'}"
    if modified:
        expected += " · modified"
    info = current_version(root)
    assert info.status_text == expected
    assert info.is_release is release
    assert info.modified is modified
    assert info.release == APP_VERSION
    assert info.display == display
    assert info.commit == commit
    return info


@pytest.mark.parametrize("annotated", [False, True])
def test_matching_tag_ignores_untracked_files(repo, annotated):
    git(repo, "tag", f"v{APP_VERSION}", *(["-m", "release"] if annotated else []))
    (repo / "scratch").touch()
    check_version(repo, release=True)


def test_detached_worktree(repo, tmp_path):
    git(repo, "tag", f"v{APP_VERSION}", "-m", "release")
    linked = tmp_path / "linked"
    git(repo, "worktree", "add", "--detach", str(linked), "HEAD")
    assert (linked / ".git").is_file()
    (repo / "CHANGELOG.md").unlink()
    check_version(repo, modified=True)
    check_version(linked, release=True)


@pytest.mark.parametrize("staged", [True, False])
def test_modified_tag(repo, staged):
    git(repo, "tag", f"v{APP_VERSION}")
    (repo / "CHANGELOG.md").write_text("edit")
    if staged:
        git(repo, "add", "CHANGELOG.md")
    check_version(repo, modified=True)


def test_after_release(repo):
    git(repo, "tag", f"v{APP_VERSION}")
    git(repo, "commit", "--allow-empty", "-m", "next")
    check_version(repo)


def test_wrong_tag_and_same_named_branch(repo):
    git(repo, "branch", f"v{APP_VERSION}")
    git(repo, "tag", "v0.0.1")
    check_version(repo)


def test_conflicting_version_tags_are_not_a_release(repo):
    git(repo, "tag", f"v{APP_VERSION}")
    git(repo, "tag", "v0.0.1", "-m", "conflict")
    check_version(repo)


def test_git_environment_cannot_redirect_checkout(repo, monkeypatch):
    from core.version_info import current_version

    git(repo, "tag", f"v{APP_VERSION}")
    commit = git(repo, "rev-parse", "HEAD")[:7]
    monkeypatch.setenv("GIT_OBJECT_DIRECTORY", str(repo / "missing-objects"))
    monkeypatch.setenv("GIT_INDEX_FILE", str(repo / "other-index"))
    monkeypatch.setenv("GIT_CONFIG_COUNT", "invalid")
    info = current_version(repo)
    assert info.is_release and info.commit == commit
    assert info.status_text == f"NPA v{APP_VERSION}"


def test_process_snapshot(repo):
    from core.version_info import current_version

    info = check_version(repo)
    git(repo, "tag", f"v{APP_VERSION}")
    assert current_version(repo) is info
    with pytest.raises(FrozenInstanceError):
        info.commit = None


@pytest.mark.parametrize("empty_git_dir", [False, True])
def test_unpacked_release_ignores_enclosing_repository(repo, empty_git_dir):
    git(repo, "tag", f"v{APP_VERSION}")
    unpacked = repo / "package"
    unpacked.mkdir()
    if empty_git_dir:
        (unpacked / ".git").mkdir()
    check_version(unpacked, verified=False)


@pytest.mark.parametrize("output", ["", "HEAD"])
def test_unresolved_head(repo, monkeypatch, output):
    monkeypatch.setattr(subprocess, "run", lambda *args, **kwargs:
                        subprocess.CompletedProcess(args, 0, stdout=output))
    check_version(repo, verified=False)


@pytest.mark.parametrize("failure", [
    FileNotFoundError("git"), subprocess.TimeoutExpired("git", 3), RuntimeError("unavailable"),
    subprocess.CalledProcessError(1, "git"),
])
def test_git_failure(repo, monkeypatch, failure):
    calls = []

    def fail(command, **kwargs):
        calls.append(kwargs)
        raise failure

    monkeypatch.setattr(subprocess, "run", fail)
    check_version(repo, verified=False)
    assert len(calls) == 1
    assert Path(calls[0]["cwd"]) == repo
    assert calls[0]["timeout"] == 3


def test_status_timeout_after_tag_match_is_unverified(repo, monkeypatch):
    git(repo, "tag", f"v{APP_VERSION}")
    run = subprocess.run
    timeouts = []

    def timeout_on_status(command, **kwargs):
        timeouts.append(kwargs["timeout"])
        if "status" in command:
            raise subprocess.TimeoutExpired(command, kwargs["timeout"])
        return run(command, **kwargs)

    monkeypatch.setattr(subprocess, "run", timeout_on_status)
    check_version(repo, verified=False)
    assert timeouts == [3, 3, 3]


def test_import_does_not_probe_or_load_qt():
    subprocess.run([sys.executable, "-c", """
import subprocess, sys
def fail(*args, **kwargs):
    raise SystemExit('probed Git at import')
subprocess.Popen = fail
import core.version_info
assert 'PyQt6' not in sys.modules
"""], cwd=Path(__file__).resolve().parents[1], check=True)


def run_check(repo, version=APP_VERSION, *, require_tag=False):
    source = Path(__file__).resolve().parents[1]
    for name in ("core/version_info.py", "scripts/check_release_version.py"):
        (repo / name).parent.mkdir(exist_ok=True)
        shutil.copyfile(source / name, repo / name)
    (repo / "core/__init__.py").write_text(f'APP_VERSION = "{version}"\nAPP_STAGE = "B9.0"\n')
    command = [sys.executable, str(repo / "scripts/check_release_version.py")]
    if require_tag:
        command.append("--require-tag")
    return subprocess.run(command, capture_output=True, text=True, cwd=repo.parent)


@pytest.mark.parametrize("tags,success", [
    ([], True), (["daily"], True), ([f"v{APP_VERSION}"], True),
    (["v0.0.1"], False), ([f"v{APP_VERSION}", "v0.0.1"], False),
])
def test_check_head_tags(repo, tags, success):
    for tag in tags:
        git(repo, "tag", tag, "-m", "tag")
    result = run_check(repo)
    assert (result.returncode == 0) is success, result.stderr
    expected = f"NPA v{APP_VERSION}"
    if tags != [f"v{APP_VERSION}"]:
        expected += f'-dev · {git(repo, "rev-parse", "HEAD")[:7]}'
    assert expected in result.stdout.splitlines()


def test_require_tag_rejects_clean_untagged_commit(repo):
    result = run_check(repo, require_tag=True)
    assert result.returncode != 0
    assert f"v{APP_VERSION}" in result.stderr
    assert f"NPA v{APP_VERSION}-dev" in result.stdout


def test_require_tag_accepts_clean_release(repo):
    git(repo, "tag", f"v{APP_VERSION}", "-m", "release")
    result = run_check(repo, require_tag=True)
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == f"NPA v{APP_VERSION}"


def test_require_tag_rejects_modified_release(repo):
    git(repo, "tag", f"v{APP_VERSION}")
    (repo / "CHANGELOG.md").write_text(f"## {APP_VERSION}\n")
    result = run_check(repo, require_tag=True)
    assert result.returncode != 0
    assert "uncommitted" in result.stderr
    assert " · modified" in result.stdout


@pytest.mark.parametrize("version,heading,error", [
    ("4.1", "4.1", "APP_VERSION"),
    ("04.1.0", "04.1.0", "APP_VERSION"),
    ("4.1.0rc1", "4.1.0rc1", "APP_VERSION"),
    ("4.1.0", "4.1.01", "CHANGELOG.md"),
    ("4.1.0", "4.1.0rc1", "CHANGELOG.md"),
])
def test_check_rejects_invalid_version_or_first_heading(repo, version, heading, error):
    (repo / "CHANGELOG.md").write_text(f"## {heading}\n## {version}\n")
    git(repo, "commit", "-am", "change heading")
    result = run_check(repo, version)
    assert result.returncode != 0
    assert error in result.stderr
    assert f"NPA v{version}-dev" in result.stdout


def test_check_requires_clean_verified_checkout(repo):
    git(repo, "tag", f"v{APP_VERSION}")
    (repo / "CHANGELOG.md").write_text(f"## {APP_VERSION}\n")
    result = run_check(repo)
    assert result.returncode != 0 and " · modified" in result.stdout
    (repo / ".git").rename(repo / "hidden")
    result = run_check(repo)
    assert result.returncode != 0 and " · unverified" in result.stdout
