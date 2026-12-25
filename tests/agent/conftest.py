import pytest

from agent.graph import handle_request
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
def send(live, test_path, store):
    """Send a client message through the flow, without Docker, and return the saved request."""

    def send(message, brain=None):
        request_id = handle_request(
            message, brain or MockBrain(), store, live, test_path, serve=lambda: None
        )
        return store.get(request_id)

    return send
