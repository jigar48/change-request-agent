import pytest

from agent.editor import EditError, Editor


@pytest.fixture
def events():
    return []


@pytest.fixture
def editor(live, events):
    return Editor(live, log=lambda kind, detail: events.append((kind, detail)))


@pytest.mark.parametrize(
    "path",
    [
        "app/main.py",
        ".git/config",
        "Dockerfile",
        "content",
        "",
        "../live/content/site.json",
        "content/../app/main.py",
        "./../secret",
        "/etc/passwd",
        "tests/shop/test_shop.py",
        "../../tests/shop/test_shop.py",
        "content/\0site.json",
    ],
)
def test_paths_outside_the_allowed_folders_are_refused(editor, events, path):
    with pytest.raises(EditError):
        editor.read_file(path)
    with pytest.raises(EditError):
        editor.replace_text(path, "a", "b")
    assert events == [("path_refused", path)] * 2


@pytest.mark.parametrize("target", ["app", "app/main.py"])
def test_symlinks_are_refused(editor, live, target):
    link = live / "content" / "link"
    link.symlink_to(live / target)
    path = "content/link/main.py" if target == "app" else "content/link"
    with pytest.raises(EditError, match="symlinks"):
        editor.read_file(path)
    assert path not in editor.list_files()


def test_lists_only_editable_files(editor):
    files = editor.list_files()
    assert "content/site.json" in files
    assert {file.split("/")[0] for file in files} == {"content", "templates", "static"}


def test_replaced_text_must_be_unique(editor, live):
    before = (live / "content/site.json").read_text(encoding="utf-8")
    for old in ("", "not in the file", '"slug"'):
        with pytest.raises(EditError, match="exactly once"):
            editor.replace_text("content/site.json", old, "x")
    assert (live / "content/site.json").read_text(encoding="utf-8") == before
