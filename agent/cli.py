"""Handle one client message from the command line."""

import argparse
import os
import sys

from dotenv import load_dotenv

from agent.brain import Brain, BrainError
from agent.config import DEFAULT_MODEL, LIVE_URL, REVIEW_URL, ROOT, TEST_URL, WORKSPACE
from agent.graph import Flow
from agent.jobs import handle_request
from agent.mock import MockBrain
from agent.store import Store


def make_brain(mode: str) -> Brain:
    if mode == "mock":
        return MockBrain()
    load_dotenv(ROOT / ".env")
    api_key = os.environ.get("ANTHROPIC_API_KEY", "").strip()
    if not api_key:
        raise BrainError("ANTHROPIC_API_KEY is not set. Add it to .env, or use --mock.")
    from agent.claude import ClaudeBrain

    model = os.environ.get("AGENT_MODEL") or DEFAULT_MODEL
    return ClaudeBrain(api_key, model, WORKSPACE / "claude")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("message", help="what the client wrote")
    parser.add_argument("--mock", action="store_true", help="use fixed rules, no API key needed")
    args = parser.parse_args()

    if not (WORKSPACE / "live").exists():
        sys.exit("workspace/live is missing. Run: uv run python scripts/setup_live.py")

    store = Store(WORKSPACE / "agent.db")
    try:
        flow = Flow(make_brain("mock" if args.mock else "claude"), store, WORKSPACE)
    except BrainError as error:
        sys.exit(str(error))
    request_id = handle_request(args.message, flow)

    request = store.get(request_id)
    print(f"Request {request_id} ({request['mode']} mode)")
    for event in store.events(request_id):
        print(f"  {event['kind']:<18} {event['detail']}")
    print(f"Status: {request['status']}")
    if request["reason"]:
        print(f"Reply:  {request['reason']}")
    if request["cost_usd"] is not None:
        print(f"Cost:   ${request['cost_usd']:.4f} (estimate)")
    if request["status"] == "checks_failed":
        print(f"\n{request['test_output']}")
    if request["test_output"]:
        print(f"Screenshots: {flow.screenshots(request_id)}")
    if request["status"] == "awaiting_approval":
        print(f"\n{request['diff']}")
        print(f"Test copy: {TEST_URL}   Live: {LIVE_URL} (unchanged)")
        print(f"Review it: {REVIEW_URL}/requests/{request_id}  (start with: uv run python -m agent.web)")
    return 1 if request["status"] in ("blocked", "checks_failed", "failed") else 0


if __name__ == "__main__":
    sys.exit(main())
