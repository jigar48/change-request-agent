"""Publish an approved change to the live shop, or undo it. The only code that changes live."""

from pathlib import Path

import httpx

from agent.git import git
from agent.store import Store


class PublishRefused(Exception):
    pass


def site_is_up(url: str) -> bool:
    try:
        return httpx.get(url, timeout=5).status_code == 200
    except httpx.TransportError:
        return False


def check_live_unchanged(request: dict, live: Path) -> None:
    """Refuse if live is no longer the version the change was tested against."""
    if git(live, "status", "--porcelain").strip():
        raise PublishRefused("workspace/live has uncommitted changes. Commit or restore them first.")
    if git(live, "branch", "--show-current").strip() != "main":
        raise PublishRefused("workspace/live is not on its main branch.")
    if git(live, "rev-parse", "HEAD").strip() != request["base_commit"]:
        raise PublishRefused(
            "The live shop has changed since this was tested. Use Request changes to redo it."
        )


def publish(store: Store, live: Path, request_id: str) -> None:
    """Move live to the approved commit.

    This does not trust the flow that calls it. It looks up the recorded approval itself.
    """
    request = store.get(request_id)
    commit_id = request["commit_id"]
    if not commit_id or not store.is_approved(request_id, commit_id):
        raise PublishRefused("There is no approval for this commit.")
    if commit_id != request["tested_commit"]:
        raise PublishRefused("This commit has not passed the checks.")
    if git(live, "rev-parse", f"refs/heads/{request['branch']}").strip() != commit_id:
        raise PublishRefused("The branch has changed since it was approved.")
    if git(live, "rev-parse", "HEAD").strip() == commit_id:
        return  # already merged before a restart
    check_live_unchanged(request, live)
    # Fast-forward only: live becomes exactly the tested commit, or nothing happens.
    git(live, "merge", "--ff-only", "--quiet", commit_id)


def roll_back(live: Path, base_commit: str, commit_id: str) -> None:
    """Return live to the version before commit_id. The commit stays on its own branch."""
    head = git(live, "rev-parse", "HEAD").strip()
    if head == base_commit:
        return  # already rolled back before a restart
    if head != commit_id:
        raise RuntimeError("Could not roll back: the live shop is on an unexpected commit")
    git(live, "reset", "--hard", "--quiet", base_commit)


def draft_reply(summary: str, link: str) -> str:
    return (
        "Hello,\n\n"
        f"The change you asked for is now live:\n{summary}\n\n"
        f"You can see it here: {link}\n"
        "I have attached a screenshot.\n\n"
        "Let me know if you would like anything adjusted.\n"
    )
