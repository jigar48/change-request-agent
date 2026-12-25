"""What happens when the checks fail. The checks here are scripted, so these run fast."""

import json

from agent.checks import CheckResult
from agent.git import git
from agent.mock import MockBrain
from agent.store import Store

BANNER_REQUEST = "Change the homepage banner to 20% OFF."


class RecordingBrain(MockBrain):
    def __init__(self):
        self.feedback = []

    def edit(self, message, summary, editor, comments, feedback=""):
        self.feedback.append(feedback)
        super().edit(message, summary, editor, comments)
        editor.replace_text("static/style.css", ":root {", f"/* try {len(self.feedback)} */ :root {{")


def failing(times):
    """A check that fails the given number of times, then passes."""
    results = [CheckResult("output of the failed tests", ["The shop tests failed"])] * times
    return lambda *args: results.pop() if results else CheckResult("all good")


def test_fails_once_then_passes(send, live, test_path):
    brain = RecordingBrain()
    request = send(BANNER_REQUEST, brain, check=failing(1))

    assert (request["status"], request["attempts"]) == ("awaiting_approval", 2)
    assert brain.feedback[0] == ""
    assert "output of the failed tests" in brain.feedback[1]
    # Still a single commit on top of live, holding the final version of the files.
    assert git(live, "rev-parse", request["branch"]).strip() == request["commit_id"]
    assert git(live, "rev-parse", f"{request['branch']}^").strip() == request["base_commit"]
    assert "try 2" in git(live, "show", f"{request['commit_id']}:static/style.css")


def test_stops_after_two_retries(send, store):
    brain = RecordingBrain()
    request = send(BANNER_REQUEST, brain, check=failing(99))

    assert (request["status"], request["attempts"]) == ("checks_failed", 3)
    assert len(brain.feedback) == 3
    assert "The shop tests failed" in request["reason"]
    kinds = [event["kind"] for event in store.events(request["id"])]
    assert kinds.count("checks_failed") == 3
    assert "checks_passed" not in kinds


def test_a_forbidden_edit_is_not_retried(send, test_path):
    class RogueBrain(RecordingBrain):
        def edit(self, message, summary, editor, comments, feedback=""):
            super().edit(message, summary, editor, comments, feedback)
            (test_path / "app" / "main.py").write_text("hacked", encoding="utf-8")

    brain = RogueBrain()
    assert send(BANNER_REQUEST, brain)["status"] == "blocked"
    assert len(brain.feedback) == 1


def test_a_copy_that_changes_during_the_checks_is_not_ready(send, test_path):
    def meddling_check(*args):
        (test_path / "content" / "extra.txt").write_text("x", encoding="utf-8")
        return CheckResult("all good")

    request = send(BANNER_REQUEST, check=meddling_check)
    assert request["status"] == "failed"
    assert "changed while" in request["reason"]


def test_databases_from_the_first_version_still_open(tmp_path):
    import sqlite3

    path = tmp_path / "old.db"
    db = sqlite3.connect(path)
    db.execute(
        "CREATE TABLE requests (id TEXT PRIMARY KEY, created_at TEXT, message TEXT, mode TEXT,"
        " status TEXT, summary TEXT, reason TEXT, branch TEXT, base_commit TEXT, commit_id TEXT,"
        " diff TEXT, cost_usd REAL)"
    )
    db.close()
    store = Store(path)
    store.create("abc", "hello", "mock")
    store.update("abc", page="/", attempts=1)
    assert json.loads(json.dumps(store.get("abc")))["attempts"] == 1
