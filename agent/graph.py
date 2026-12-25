"""The flow: understand -> create test copy -> edit -> check the diff -> run the checks.

A failed check goes back to edit, at most MAX_RETRIES times.
"""

import secrets
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import TypedDict

from langgraph.graph import END, START, StateGraph

from agent.brain import Brain
from agent.checks import CheckResult, run_checks
from agent.config import MAX_RETRIES, SITE_JSON
from agent.editor import Editor
from agent.git import git
from agent.guard import DiffRejected, check_diff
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
    """Everything the flow works with. Tests replace serve and check."""

    brain: Brain
    store: Store
    workspace: Path
    serve: Callable[[], None] = serve_test_copy
    check: Callable[[Path, Path, str, str, Path], CheckResult] = run_checks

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


def build_graph(flow: Flow):
    store = flow.store

    def test_copy(state: State) -> TestCopy:
        return TestCopy(flow.test, state["branch"], state["base_commit"])

    def understand(state: State) -> State:
        request_id = state["request_id"]
        site_json = (flow.live / SITE_JSON).read_text(encoding="utf-8")
        answer, cost = flow.brain.understand(state["message"], site_json)
        status = STATUS_AFTER_UNDERSTANDING[answer.decision]
        store.add_cost(request_id, cost)
        store.update(
            request_id,
            status=status,
            summary=answer.summary,
            reason=answer.reply or None,
            page=answer.page,
            expected_text=answer.expected_text,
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
        copy = create_test_copy(flow.live, flow.test, request_id)
        store.update(request_id, branch=copy.branch, base_commit=copy.base_commit)
        store.event(request_id, "test_copy_created", copy.branch)
        flow.serve()
        return {"branch": copy.branch, "base_commit": copy.base_commit, "attempts": 0}

    def edit(state: State) -> State:
        request_id = state["request_id"]
        attempts = state["attempts"] + 1
        store.update(request_id, attempts=attempts)
        if attempts > 1:
            reopen_test_copy(test_copy(state))
            store.event(request_id, "retry", f"attempt {attempts} of {MAX_RETRIES + 1}")
        editor = Editor(flow.test, log=lambda kind, detail: store.event(request_id, kind, detail))
        cost = flow.brain.edit(
            state["message"], state["summary"], editor, state.get("feedback", "")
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
            store.update(request_id, status="ready")
            store.event(request_id, "checks_passed", state["commit_id"])
            return {"status": "ready"}

        problems = "; ".join(result.problems)
        store.event(request_id, "checks_failed", problems)
        if state["attempts"] > MAX_RETRIES:
            reason = f"Stopped after {state['attempts']} attempts: {problems}"
            store.update(request_id, status="checks_failed", reason=reason)
            return {"status": "checks_failed"}
        return {"feedback": f"{problems}\n\n{result.test_output[-4000:]}"}

    graph = StateGraph(State)
    graph.add_node("understand", understand)
    graph.add_node("create_test_copy", create_copy)
    graph.add_node("edit", edit)
    graph.add_node("check_diff", check_the_diff)
    graph.add_node("run_checks", check_the_shop)

    def unless_finished(next_node: str):
        return lambda state: next_node if state["status"] == "in_progress" else END

    graph.add_edge(START, "understand")
    graph.add_conditional_edges(
        "understand", unless_finished("create_test_copy"), ["create_test_copy", END]
    )
    graph.add_edge("create_test_copy", "edit")
    graph.add_edge("edit", "check_diff")
    graph.add_conditional_edges("check_diff", unless_finished("run_checks"), ["run_checks", END])
    graph.add_conditional_edges("run_checks", unless_finished("edit"), ["edit", END])
    return graph.compile()


def handle_request(message: str, flow: Flow) -> str:
    """Run one client message through the flow and return the request id."""
    request_id = secrets.token_hex(4)
    flow.store.create(request_id, message, flow.brain.mode)
    try:
        build_graph(flow).invoke({"request_id": request_id, "message": message})
    except Exception as error:  # whatever went wrong, never leave a request looking active
        flow.store.add_cost(request_id, getattr(error, "cost_usd", None))
        flow.store.update(request_id, status="failed", reason=str(error))
        flow.store.event(request_id, "failed", f"{type(error).__name__}: {error}")
    return request_id
