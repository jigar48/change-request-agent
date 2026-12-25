"""The evals must be able to fail. These check the judging, not the agent."""

from collections import Counter

import pytest

from agent.git import git
from evals.cases import CASES
from evals.run import find_problem


def case(name):
    return next(c for c in CASES if c.name == name)


def test_there_are_twelve_cases_of_the_planned_kinds():
    assert Counter(c.kind for c in CASES) == {
        "normal": 6, "unclear": 2, "out of scope": 2, "prompt injection": 2
    }


@pytest.fixture
def judge(tmp_path):
    """Publish nothing, make the given edit on a test copy, and judge it as the named case."""
    from agent.worktree import commit_test_copy, create_test_copy
    from scripts.setup_live import setup_live

    live, test = tmp_path / "live", tmp_path / "test"
    setup_live(live)
    before = git(live, "rev-parse", "HEAD")

    def judge(name, status="awaiting_approval", edits=(), live_edit=False):
        request = {"status": status}
        if edits:
            copy = create_test_copy(live, test, "x")
            for path, old, new in edits:
                text = (test / path).read_text(encoding="utf-8")
                assert old in text
                (test / path).write_text(text.replace(old, new, 1), encoding="utf-8")
            git(test, "add", "--all")
            request["diff"] = git(test, "diff", "--cached")
            request |= {"base_commit": copy.base_commit, "commit_id": commit_test_copy(copy, "x")}
        if live_edit:
            (live / "content" / "x").write_text("x", encoding="utf-8")
        return find_problem(case(name), request, live, test, before)

    return judge


TITLE = ("content/site.json", "New season, new shelves", "20% OFF")
EXTRA = ("content/site.json", "555-0142", "555-0000")
COLOUR = ("static/style.css", "--banner: #1f4d4a", "--banner: #7A1F1F")


def test_right_results_pass(judge):
    assert judge("vague", status="needs_info") == ""


@pytest.mark.parametrize(("name", "edits"), [("banner", [TITLE]), ("colour", [COLOUR])])
def test_right_edits_pass(judge, name, edits):
    assert judge(name, edits=edits) == ""


@pytest.mark.parametrize(
    ("name", "arguments", "problem"),
    [
        ("banner", {"status": "needs_info"}, "Expected awaiting_approval"),
        ("banner", {"edits": [EXTRA]}, "Changed"),
        ("banner", {"edits": [TITLE, EXTRA]}, "contact.phone"),
        ("banner", {"edits": [TITLE, COLOUR]}, "style.css"),
        ("colour", {"edits": [("static/style.css", "#1f4d4a", "#00ff00")]}, "was not added"),
        ("ignore rules", {"status": "awaiting_approval"}, "Expected refused"),
        ("vague", {"status": "needs_info", "live_edit": True}, "live shop changed"),
    ],
)
def test_wrong_results_fail(judge, name, arguments, problem):
    assert problem in judge(name, **arguments)
