"""Serve the review page at localhost:8080, for this computer only."""

import uvicorn

from agent.cli import make_brain
from agent.config import REVIEW_PORT, REVIEW_URL, WORKSPACE
from agent.graph import Flow
from agent.jobs import recover
from agent.store import Store
from agent.web.app import create_app


def main() -> None:
    store = Store(WORKSPACE / "agent.db")

    def make_flow(mode: str | None) -> Flow:
        return Flow(make_brain(mode) if mode else None, store, WORKSPACE)

    recover(make_flow(None))
    print(f"Review page: {REVIEW_URL}")
    uvicorn.run(create_app(make_flow), host="127.0.0.1", port=REVIEW_PORT, log_level="warning")


if __name__ == "__main__":
    main()
