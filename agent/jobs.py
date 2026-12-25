"""Start a request, or carry on with one after a person's decision or a restart."""

import fcntl
import secrets
import sqlite3
from contextlib import closing, contextmanager

from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer
from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.types import Command

from agent.graph import Flow, build_graph


@contextmanager
def one_at_a_time(flow: Flow):
    """Requests share one test copy and one live shop, so jobs wait for each other.

    This works across processes, and the lock disappears if a process dies.
    """
    with open(flow.workspace / ".lock", "w") as file:
        fcntl.flock(file, fcntl.LOCK_EX)
        yield


@contextmanager
def open_graph(flow: Flow):
    # None means strict: only basic types are loaded, never arbitrary classes.
    serde = JsonPlusSerializer(allowed_msgpack_modules=None)
    path = flow.workspace / "checkpoints.db"
    with closing(sqlite3.connect(path, check_same_thread=False)) as connection:
        yield build_graph(flow, SqliteSaver(connection, serde=serde))


def run(flow: Flow, request_id: str, graph_input) -> None:
    config = {"configurable": {"thread_id": request_id}}
    try:
        with open_graph(flow) as graph:
            graph.invoke(graph_input, config, durability="sync")
    except Exception as error:  # whatever went wrong, never leave a request looking active
        flow.store.add_cost(request_id, getattr(error, "cost_usd", None))
        flow.store.update(request_id, status="failed", reason=str(error))
        flow.store.event(request_id, "failed", f"{type(error).__name__}: {error}")


def handle_request(message: str, flow: Flow) -> str:
    """Run a client message through the flow until it ends or needs approval."""
    request_id = secrets.token_hex(4)
    with one_at_a_time(flow):
        flow.store.create(request_id, message, flow.brain.mode)
        run(flow, request_id, {"request_id": request_id, "message": message, "comments": []})
    return request_id


def resume(flow: Flow, request_id: str, action: str, comment: str = "") -> None:
    """Carry on after a decision that store.decide() has already recorded."""
    with one_at_a_time(flow):
        run(flow, request_id, Command(resume={"action": action, "comment": comment}))


def recover(flow: Flow) -> None:
    """Tidy up after a stop. Finish or roll back anything that was being published."""
    with one_at_a_time(flow):  # nothing else is running now, so "active" means interrupted
        for request in flow.store.all():
            request_id = request["id"]
            if request["status"] == "publishing":
                flow.store.event(request_id, "resumed_after_restart")
                with open_graph(flow) as graph:
                    state = graph.get_state({"configurable": {"thread_id": request_id}})
                waiting = state.next == ("wait_for_approval",)
                run(flow, request_id, Command(resume={"action": "approve"}) if waiting else None)
            elif request["status"] in ("received", "in_progress"):
                reason = "The program stopped while working on this. Send the request again."
                flow.store.update(request_id, status="failed", reason=reason)
                flow.store.event(request_id, "failed", reason)
