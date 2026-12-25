import pytest

from agent.checks import CheckResult
from agent.graph import Flow
from agent.jobs import handle_request
from agent.mock import MockBrain
from agent.store import Store
from scripts.setup_live import setup_live


@pytest.fixture
def live(tmp_path):
    target = tmp_path / "live"
    setup_live(target)
    return target


@pytest.fixture
def test_path(tmp_path):
    return tmp_path / "test"


@pytest.fixture
def store(tmp_path):
    return Store(tmp_path / "agent.db")


@pytest.fixture
def make_flow(live, store):
    """A flow without Docker or a browser. Every check passes unless a test replaces it."""

    def make_flow(brain=None, **replacements):
        parts = {
            "serve": lambda: None,
            "check": lambda *args: CheckResult("not run"),
            "is_up": lambda url: True,
            "check_live": lambda *args: [],
        }
        return Flow(brain or MockBrain(), store, live.parent, **{**parts, **replacements})

    return make_flow


@pytest.fixture
def send(make_flow, store):
    """Send a client message through the flow and return the saved request."""

    def send(message, brain=None, **replacements):
        return store.get(handle_request(message, make_flow(brain, **replacements)))

    return send
