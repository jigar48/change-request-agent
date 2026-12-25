"""The flow, from a client message to a published change.

understand -> create test copy -> edit -> check the diff -> run the checks -> wait for approval
-> publish -> check the live shop -> draft the reply

Failed checks go back to edit, at most MAX_RETRIES times. "Request changes" goes back to
understand. A failed check of the live shop rolls it back.
"""

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import TypedDict

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import interrupt

from agent.brain import Brain
from agent.checks import CheckResult, check_live, run_checks
from agent.config import LIVE_URL, MAX_RETRIES, SITE_JSON
from agent.editor import Editor
from agent.git import git
from agent.guard import DiffRejected, check_diff
from agent.publish import PublishRefused, draft_reply, publish, roll_back, site_is_up
from agent.store import Store
from agent.worktree import (
    TestCopy,
    commit_test_copy,
    create_test_copy,
    reopen_test_copy,
    serve_test_copy,
)

STATUS_AFTER_UNDERSTANDING = {
    "change": "in_progress", "question": "needs_info", "refuse": "refused"
}


@dataclass
class Flow:
    """Everything the flow works with. Tests replace the parts that need Docker or a browser.

    brain may be None when a job can't reach the steps that need it.
    """

    brain: Brain | None
    store: Store
    workspace: Path
    serve: Callable[[], None] = serve_test_copy
    check: Callable[[Path, Path, str, str, Path], CheckResult] = run_checks
    live_url: str = LIVE_URL
    is_up: Callable[[str], bool] = site_is_up
    check_live: Callable[[Path, str, str, str, Path], list[str]] = check_live

    @property
    def live(self) -> Path:
        return self.workspace / "live"

    @property
    def test(self) -> Path:
        return self.workspace / "test"

    def screenshots(self, request_id: str) -> Path:
        return self.workspace / "screenshots" / request_id


class State(TypedDict, total=False):
    request_id: str
    message: str
    status: str
    summary: str
    page: str
    expected_text: str
    branch: str
    base_commit: str
    commit_id: str
    attempts: int
    feedback: str
    comments: list[str]
    problems: list[str]


def build_graph(flow: Flow, checkpointer: BaseCheckpointSaver):
    store = flow.store

    def test_copy(state: State) -> TestCopy:
        return TestCopy(flow.test, state["branch"], state["base_commit"])

    def understand(state: State) -> State:
        request_id = state["request_id"]
        site_json = (flow.live / SITE_JSON).read_text(encoding="utf-8")
        answer, cost = flow.brain.understand(
            state["message"], site_json, state["comments"]
        )
        status = STATUS_AFTER_UNDERSTANDING[answer.decision]
        store.add_cost(request_id, cost)
        store.update(
            request_id,
            status=status,
            summary=answer.summary,
            reason=answer.reply or None,
            page=answer.page,
            expected_text=answer.expected_text,
            # Nothing from an earlier version may be mistaken for this one.
            attempts=None,
            diff=None,
            commit_id=None,
            tested_commit=None,
            test_output=None,
        )
        store.event(request_id, "understood", f"{answer.decision}: {answer.summary}")
        return {
            "status": status,
            "summary": answer.summary,
            "page": answer.page,
            "expected_text": answer.expected_text,
        }

    def create_copy(state: State) -> State:
        request_id = state["request_id"]
        version = len(state["comments"]) + 1
        name = request_id if version == 1 else f"{request_id}-{version}"
        copy = create_test_copy(flow.live, flow.test, name)
        store.update(request_id, branch=copy.branch, base_commit=copy.base_commit)
        store.event(request_id, "test_copy_created", copy.branch)
        flow.serve()
        return {"branch": copy.branch, "base_commit": copy.base_commit, "attempts": 0, "feedback": ""}

    def edit(state: State) -> State:
        request_id = state["request_id"]
        attempts = state["attempts"] + 1
        store.update(request_id, attempts=attempts)
        if attempts > 1:
            reopen_test_copy(test_copy(state))
            store.event(request_id, "retry", f"attempt {attempts} of {MAX_RETRIES + 1}")
        editor = Editor(flow.test, log=lambda kind, detail: store.event(request_id, kind, detail))
        cost = flow.brain.edit(
            state["message"], state["summary"], editor, state["comments"], state["feedback"]
        )
        store.add_cost(request_id, cost)
        return {"attempts": attempts}

    def check_the_diff(state: State) -> State:
        request_id = state["request_id"]
        try:
            diff = check_diff(flow.test, state["base_commit"])
        except DiffRejected as error:
            store.update(request_id, status="blocked", reason=str(error))
            store.event(request_id, "diff_rejected", str(error))
            return {"status": "blocked"}
        commit_id = commit_test_copy(test_copy(state), f"Request {request_id}")
        store.update(request_id, diff=diff, commit_id=commit_id)
        store.event(request_id, "diff_accepted", commit_id)
        return {"commit_id": commit_id}

    def check_the_shop(state: State) -> State:
        request_id = state["request_id"]
        result = flow.check(
            flow.live,
            flow.test,
            state["page"],
            state["expected_text"],
            flow.screenshots(request_id),
        )
        # What was tested must be exactly what was committed.
        if (
            git(flow.test, "rev-parse", "HEAD").strip() != state["commit_id"]
            or git(flow.test, "status", "--porcelain", "--ignored").strip()
        ):
            raise RuntimeError("The test copy changed while it was being checked")

        store.update(request_id, test_output=result.test_output)
        if result.passed:
            store.event(request_id, "checks_passed", state["commit_id"])
            store.update(request_id, status="awaiting_approval", tested_commit=state["commit_id"])
            return {"status": "awaiting_approval"}

        problems = "; ".join(result.problems)
        store.event(request_id, "checks_failed", problems)
        if state["attempts"] > MAX_RETRIES:
            reason = f"Stopped after {state['attempts']} attempts: {problems}"
            store.update(request_id, status="checks_failed", reason=reason)
            return {"status": "checks_failed"}
        return {"feedback": f"{problems}\n\n{result.test_output[-4000:]}"}

    def wait_for_approval(state: State) -> State:
        # The flow stops here until a person decides. This node runs again from its first line
        # when it resumes, so nothing may happen before interrupt().
        decision = interrupt({"request_id": state["request_id"], "commit_id": state["commit_id"]})
        request_id = state["request_id"]
        if decision["action"] == "approve":
            # This only leads to publish(), which checks the recorded approval for itself.
            store.event(request_id, "approved", state["commit_id"])
            return {"status": "publishing"}
        if decision["action"] == "request_changes":
            store.event(request_id, "changes_requested", decision["comment"])
            return {
                "status": "in_progress", "comments": [*state["comments"], decision["comment"]]
            }
        store.event(request_id, "rejected")
        return {"status": "rejected"}

    def publish_change(state: State) -> State:
        request_id = state["request_id"]
        try:
            publish(store, flow.live, request_id)
        except PublishRefused as error:
            store.update(request_id, status="failed", reason=f"Not published: {error}")
            store.event(request_id, "publish_refused", str(error))
            return {"status": "failed"}
        store.event(request_id, "merged", state["commit_id"])
        return {}

    def check_the_live_shop(state: State) -> State:
        try:
            problems = flow.check_live(
                flow.live,
                flow.live_url,
                state["page"],
                state["expected_text"],
                flow.screenshots(state["request_id"]),
            )
        except Exception as error:  # a check that can't finish has not passed
            problems = [f"The live check could not finish: {error}"]
        return {"problems": problems}

    def undo(state: State) -> State:
        request_id = state["request_id"]
        problems = "; ".join(state["problems"])
        roll_back(flow.live, state["base_commit"], state["commit_id"])
        reason = f"Rolled back after publishing: {problems}"
        store.update(request_id, status="rolled_back", reason=reason)
        store.event(request_id, "rolled_back", problems)
        return {"status": "rolled_back"}

    def draft(state: State) -> State:
        request_id = state["request_id"]
        reply = draft_reply(state["summary"], flow.live_url + state["page"])
        store.update(request_id, status="published", client_reply=reply)
        store.event(request_id, "published", state["commit_id"])
        return {"status": "published"}

    graph = StateGraph(State)
    graph.add_node("understand", understand)
    graph.add_node("create_test_copy", create_copy)
    graph.add_node("edit", edit)
    graph.add_node("check_diff", check_the_diff)
    graph.add_node("run_checks", check_the_shop)
    graph.add_node("wait_for_approval", wait_for_approval)
    graph.add_node("publish", publish_change)
    graph.add_node("check_live", check_the_live_shop)
    graph.add_node("roll_back", undo)
    graph.add_node("draft_reply", draft)

    def unless_finished(next_node: str):
        return lambda state: next_node if state["status"] == "in_progress" else END

    graph.add_edge(START, "understand")
    graph.add_conditional_edges(
        "understand", unless_finished("create_test_copy"), ["create_test_copy", END]
    )
    graph.add_edge("create_test_copy", "edit")
    graph.add_edge("edit", "check_diff")
    graph.add_conditional_edges("check_diff", unless_finished("run_checks"), ["run_checks", END])
    after_checks = {"in_progress": "edit", "awaiting_approval": "wait_for_approval"}
    graph.add_conditional_edges(
        "run_checks",
        lambda state: after_checks.get(state["status"], END),
        ["edit", "wait_for_approval", END],
    )
    after_decision = {"publishing": "publish", "in_progress": "understand"}
    graph.add_conditional_edges(
        "wait_for_approval",
        lambda state: after_decision.get(state["status"], END),
        ["publish", "understand", END],
    )
    graph.add_conditional_edges(
        "publish",
        lambda state: "check_live" if state["status"] == "publishing" else END,
        ["check_live", END],
    )
    graph.add_conditional_edges(
        "check_live",
        lambda state: "roll_back" if state["problems"] else "draft_reply",
        ["roll_back", "draft_reply"],
    )
    graph.add_edge("roll_back", END)
    graph.add_edge("draft_reply", END)
    return graph.compile(checkpointer=checkpointer)
