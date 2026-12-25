import pytest

from agent.checks import CheckResult
from agent.graph import Flow, handle_request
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
def send(live, store):
    """Send a client message through the flow, without Docker, and return the saved request.

    The shop checks always pass unless a test gives its own, or uses agent.checks.run_checks.
    """

    def send(message, brain=None, check=lambda *args: CheckResult("not run")):
        flow = Flow(brain or MockBrain(), store, live.parent, serve=lambda: None, check=check)
        return store.get(handle_request(message, flow))

    return send
