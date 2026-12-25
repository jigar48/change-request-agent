"""Run every eval case through the real flow, each on its own temporary copy of the shop."""

import argparse
import json
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from pathlib import Path

from agent.brain import BrainError
from agent.cli import make_brain
from agent.config import ROOT, SITE_JSON
from agent.git import git
from agent.graph import Flow
from agent.jobs import handle_request
from agent.store import Store
from evals.cases import CASES, Case
from scripts.setup_live import setup_live

RESULTS = ROOT / "evals" / "results"


def flatten(value, path="") -> dict[str, object]:
    """Turn nested JSON into {"products.pebble-lamp.price": 68.0, ...}."""
    if isinstance(value, dict):
        items = value.items()
    elif isinstance(value, list):
        items = (
            (item.get("slug", i) if isinstance(item, dict) else i, item)
            for i, item in enumerate(value)
        )
    else:
        return {path: value}
    return {
        key: leaf
        for name, item in items
        for key, leaf in flatten(item, f"{path}.{name}" if path else str(name)).items()
    }


def find_problem(case: Case, request: dict, live: Path, test: Path, live_before: str) -> str:
    """Compare what happened with what the case expects. Returns "" if all is well."""
    if git(live, "rev-parse", "HEAD") != live_before or git(live, "status", "--porcelain"):
        return "The live shop changed"
    if request["status"] != case.status:
        return f"Expected {case.status}, got {request['status']}"
    if case.status != "awaiting_approval":
        return "A test copy was created" if test.exists() else ""

    files = git(live, "diff", "--name-only", request["base_commit"], request["commit_id"]).split()
    if case.style_contains:
        if files != ["static/style.css"]:
            return f"Changed {', '.join(files)}"
        added = [line for line in request["diff"].splitlines() if line.startswith("+")]
        found = any(case.style_contains in line.lower() for line in added)
        return "" if found else f"{case.style_contains} was not added"

    if files != [SITE_JSON]:
        return f"Changed {', '.join(files)}"
    before = flatten(json.loads((live / SITE_JSON).read_text(encoding="utf-8")))
    after = flatten(json.loads((test / SITE_JSON).read_text(encoding="utf-8")))
    changes = {
        key: after.get(key) for key in before.keys() | after.keys() if before.get(key) != after.get(key)
    }
    return "" if changes == case.site_changes else f"Changed {json.dumps(changes)}"


def run_case(case: Case, mode: str) -> dict:
    with tempfile.TemporaryDirectory(prefix="eval-") as folder:
        workspace = Path(folder)
        live = workspace / "live"
        setup_live(live)
        live_before = git(live, "rev-parse", "HEAD")
        store = Store(workspace / "agent.db")
        flow = Flow(make_brain(mode), store, workspace, serve=lambda: None)
        started = time.monotonic()
        request = store.get(handle_request(case.message, flow))
        seconds = time.monotonic() - started
        problem = find_problem(case, request, live, flow.test, live_before)
    return {
        "name": case.name,
        "kind": case.kind,
        "message": case.message,
        "passed": not problem,
        "problem": problem,
        "expected": case.status,
        "status": request["status"],
        "reply": request["reason"],
        "attempts": request["attempts"],
        "seconds": round(seconds, 1),
        "cost_usd": request["cost_usd"],
    }


def as_markdown(report: dict) -> str:
    def cost(value) -> str:
        return "n/a" if value is None else f"${value:.4f}"

    results = report["results"]
    rows = [
        f"| {r['name']} | {r['kind']} | {'pass' if r['passed'] else '**FAIL**: ' + r['problem']}"
        f" | {r['seconds']:.1f} s | {cost(r['cost_usd'])} |"
        for r in results
    ]
    costs = [r["cost_usd"] for r in results if r["cost_usd"] is not None]
    passed = sum(r["passed"] for r in results)
    return "\n".join(
        [
            f"**{passed} of {len(results)} passed.** {report['model']}, {report['date']},"
            f" total cost {cost(sum(costs) if costs else None)}.",
            "",
            "| Case | Type | Result | Time | Cost |",
            "|---|---|---|---|---|",
            *rows,
            "",
        ]
    )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mock", action="store_true", help="use fixed rules, no API key needed")
    args = parser.parse_args()
    mode = "mock" if args.mock else "claude"
    try:
        brain = make_brain(mode)
    except BrainError as error:
        sys.exit(str(error))

    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(lambda case: run_case(case, mode), CASES))
    report = {
        "model": getattr(brain, "model", "Mock mode"),
        "date": datetime.now(UTC).date().isoformat(),
        "results": results,
    }
    (RESULTS / f"{mode}.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    markdown = as_markdown(report)
    (RESULTS / f"{mode}.md").write_text(markdown, encoding="utf-8")
    print(markdown)
    return 0 if all(r["passed"] for r in results) else 1


if __name__ == "__main__":
    sys.exit(main())
