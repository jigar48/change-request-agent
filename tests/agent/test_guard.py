import os

import pytest

from agent.guard import DiffRejected, check_diff
from agent.worktree import create_test_copy


@pytest.fixture
def copy(live, test_path):
    return create_test_copy(live, test_path, "abc123")


def add_symlink(root):
    (root / "static" / "link").symlink_to("/etc/passwd")


def make_executable(root):
    os.chmod(root / "static" / "style.css", 0o755)


def rename_out_of_allowed_folder(root):
    (root / "static" / "icon.svg").rename(root / "app" / "icon.svg")


def add_ignored_file(root):
    (root / "app" / "__pycache__").mkdir()
    (root / "app" / "__pycache__" / "main.pyc").write_text("x")


@pytest.mark.parametrize(
    ("change", "reason"),
    [
        (lambda root: None, "Nothing was changed"),
        (lambda root: (root / "app/main.py").write_text("x"), "outside"),
        (lambda root: (root / "app/main.py").unlink(), "outside"),
        (lambda root: (root / "new.txt").write_text("x"), "outside"),
        (lambda root: (root / "contents").mkdir() or (root / "contents/a").write_text("x"), "outside"),
        (rename_out_of_allowed_folder, "outside"),
        (add_symlink, "symlink"),
        (make_executable, "file mode"),
        (add_ignored_file, "ignored"),
        (lambda root: (root / "content/site.json").write_text("{,}"), "not valid JSON"),
        (lambda root: (root / "content/site.json").write_text("[]"), "JSON object"),
        (lambda root: (root / "content/site.json").unlink(), "not valid JSON"),
    ],
)
def test_bad_diffs_are_rejected(copy, change, reason):
    change(copy.path)
    with pytest.raises(DiffRejected, match=reason):
        check_diff(copy.path, copy.base_commit)


def test_allowed_change_returns_the_diff(copy):
    style = copy.path / "static" / "style.css"
    style.write_text(style.read_text() + "\n.new { color: red; }\n")
    assert "+.new { color: red; }" in check_diff(copy.path, copy.base_commit)
