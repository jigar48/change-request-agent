"""Create the test copy: a git worktree of the live shop on its own branch."""

import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path

from agent.config import ROOT
from agent.git import git


@dataclass
class TestCopy:
    __test__ = False  # not a pytest class

    path: Path
    branch: str
    base_commit: str


def create_test_copy(live: Path, path: Path, request_id: str) -> TestCopy:
    """Replace the test copy folder with a fresh one. Earlier branches are kept."""
    if git(live, "status", "--porcelain").strip():
        raise RuntimeError("workspace/live has uncommitted changes. Commit or restore them first.")
    if path.exists():
        shutil.rmtree(path)
    git(live, "worktree", "prune")

    base_commit = git(live, "rev-parse", "HEAD").strip()
    branch = f"request/{request_id}"
    git(live, "worktree", "add", "--quiet", "-b", branch, str(path.resolve()), base_commit)
    return TestCopy(path, branch, base_commit)


def commit_test_copy(copy: TestCopy, message: str) -> str:
    """Commit what the diff check staged and return the commit id."""
    git(copy.path, "commit", "--quiet", "-m", message)
    return git(copy.path, "rev-parse", "HEAD").strip()


def reopen_test_copy(copy: TestCopy) -> None:
    """Undo the commit but keep the files, so a retry still ends in a single commit."""
    git(copy.path, "reset", "--soft", copy.base_commit)


def serve_test_copy() -> None:
    """Serve the test copy at localhost:8001. Recreated because the folder is a new one."""
    result = subprocess.run(
        ["docker", "compose", "up", "--detach", "--force-recreate", "--wait", "test"],
        cwd=ROOT, capture_output=True, text=True,
    )
    if result.returncode != 0:
        raise RuntimeError(f"Could not start the test copy: {result.stderr.strip()[-500:]}")
