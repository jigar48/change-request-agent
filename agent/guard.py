"""Check a finished edit before it is committed. Plain code: no AI, no trust in the editor."""

import json
from pathlib import Path

from agent.config import ALLOWED_FOLDERS, SITE_JSON
from agent.git import git

REGULAR_FILE = "100644"
NO_FILE = "000000"


class DiffRejected(Exception):
    pass


def check_diff(copy: Path, base_commit: str) -> str:
    """Stage everything in the test copy, check it, and return the diff."""
    if git(copy, "rev-parse", "HEAD").strip() != base_commit:
        raise DiffRejected("The test copy no longer starts from the live version")

    git(copy, "add", "--all")
    if git(copy, "status", "--porcelain", "--ignored").find("!! ") != -1:
        raise DiffRejected("The test copy contains ignored files")

    # --raw -z prints ":old_mode new_mode old_hash new_hash status\0path\0" for each file.
    fields = git(
        copy, "diff", "--cached", "--raw", "-z", "--no-renames", "--no-ext-diff", base_commit
    ).split("\0")[:-1]
    if not fields:
        raise DiffRejected("Nothing was changed")
    for info, path in zip(fields[::2], fields[1::2], strict=True):
        old_mode, new_mode = info.lstrip(":").split()[:2]
        folder, separator, _ = path.partition("/")
        if not separator or folder not in ALLOWED_FOLDERS:
            raise DiffRejected(f"{path} is outside the allowed folders")
        if not {old_mode, new_mode} <= {REGULAR_FILE, NO_FILE}:
            raise DiffRejected(f"{path} is a symlink or has a changed file mode")

    try:
        site = json.loads((copy / SITE_JSON).read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise DiffRejected(f"{SITE_JSON} is not valid JSON: {error}") from error
    if not isinstance(site, dict):
        raise DiffRejected(f"{SITE_JSON} must contain a JSON object")

    return git(copy, "diff", "--cached", "--no-color", "--no-ext-diff", base_commit)
