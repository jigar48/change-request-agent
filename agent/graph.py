"""The flow: understand -> create test copy -> edit -> check the diff."""

import secrets
from collections.abc import Callable
from pathlib import Path
from typing import TypedDict

from langgraph.graph import END, START, StateGraph

from agent.brain import Brain, BrainError
from agent.config import SITE_JSON
from agent.editor import EditError, Editor
from agent.guard import DiffRejected, check_diff
from agent.store import Store
from agent.worktree import TestCopy, commit_test_copy, create_test_copy

ENDINGS = {"question": "needs_info", "refuse": "refused"}


class State(TypedDict, total=False):
    request_id: str
    message: str
    decision: str
    summary: str
    branch: str
    base_commit: str


def build_graph(brain: Brain, store: Store, live: Path, test: Path, serve: Callable[[], None]):
    def understand(state: State) -> State:
        request_id = state["request_id"]
        site_json = (live / SITE_JSON).read_text(encoding="utf-8")
        answer, cost = brain.understand(state["message"], site_json)
        store.add_cost(request_id, cost)
        store.update(
            request_id,
            status=ENDINGS.get(answer.decision, "in_progress"),
            summary=answer.summary,
            reason=answer.reply or None,
        )
        store.event(request_id, "understood", f"{answer.decision}: {answer.summary}")
        return {"decision": answer.decision, "summary": answer.summary}

    def create_copy(state: State) -> State:
        request_id = state["request_id"]
        copy = create_test_copy(live, test, request_id)
        store.update(request_id, branch=copy.branch, base_commit=copy.base_commit)
        store.event(request_id, "test_copy_created", copy.branch)
        serve()
        return {"branch": copy.branch, "base_commit": copy.base_commit}

    def edit(state: State) -> State:
        request_id = state["request_id"]
        editor = Editor(test, log=lambda kind, detail: store.event(request_id, kind, detail))
        store.add_cost(request_id, brain.edit(state["message"], state["summary"], editor))
        return {}

    def check(state: State) -> State:
        request_id = state["request_id"]
        try:
            diff = check_diff(test, state["base_commit"])
        except DiffRejected as error:
            store.update(request_id, status="blocked", reason=str(error))
            store.event(request_id, "diff_rejected", str(error))
            return {}
        copy = TestCopy(test, state["branch"], state["base_commit"])
        commit_id = commit_test_copy(copy, f"Request {request_id}")
        store.update(request_id, status="ready", diff=diff, commit_id=commit_id)
        store.event(request_id, "diff_accepted", commit_id)
        return {}

    graph = StateGraph(State)
    graph.add_node("understand", understand)
    graph.add_node("create_test_copy", create_copy)
    graph.add_node("edit", edit)
    graph.add_node("check_diff", check)
    graph.add_edge(START, "understand")
    graph.add_conditional_edges(
        "understand",
        lambda state: "create_test_copy" if state["decision"] == "change" else END,
        ["create_test_copy", END],
    )
    graph.add_edge("create_test_copy", "edit")
    graph.add_edge("edit", "check_diff")
    graph.add_edge("check_diff", END)
    return graph.compile()


def handle_request(
    message: str, brain: Brain, store: Store, live: Path, test: Path, serve: Callable[[], None]
) -> str:
    """Run one client message through the flow and return the request id."""
    request_id = secrets.token_hex(4)
    store.create(request_id, message, brain.mode)
    graph = build_graph(brain, store, live, test, serve)
    try:
        graph.invoke({"request_id": request_id, "message": message})
    except (BrainError, EditError, RuntimeError, OSError) as error:
        store.add_cost(request_id, getattr(error, "cost_usd", None))
        store.update(request_id, status="failed", reason=str(error))
        store.event(request_id, "failed", str(error))
    return request_id
