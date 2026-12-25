"""Handle one client message from the command line."""

import argparse
import os
import sys

from dotenv import load_dotenv

from agent.config import DEFAULT_MODEL, ROOT, WORKSPACE
from agent.graph import Flow, handle_request
from agent.mock import MockBrain
from agent.store import Store


def make_brain(mock: bool):
    if mock:
        return MockBrain()
    load_dotenv(ROOT / ".env")
    api_key = os.environ.get("ANTHROPIC_API_KEY", "").strip()
    if not api_key:
        sys.exit("ANTHROPIC_API_KEY is not set. Add it to .env, or use --mock.")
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
    flow = Flow(make_brain(args.mock), store, WORKSPACE)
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
    if request["status"] == "ready":
        print(f"\n{request['diff']}")
        print("Test copy: http://localhost:8001   Live: http://localhost:8000 (unchanged)")
    return 1 if request["status"] in ("blocked", "checks_failed", "failed") else 0


if __name__ == "__main__":
    sys.exit(main())
