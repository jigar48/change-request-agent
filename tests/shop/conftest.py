import json
import os
from pathlib import Path

import httpx
import pytest

from agent.shop_server import run_shop

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture(scope="session")
def shop_dir() -> Path:
    """The shop copy under test: SHOP_DIR if set, otherwise shop/."""
    return Path(os.environ.get("SHOP_DIR", ROOT / "shop")).resolve()


@pytest.fixture(scope="session")
def site(shop_dir) -> dict:
    return json.loads((shop_dir / "content" / "site.json").read_text(encoding="utf-8"))


@pytest.fixture(scope="session")
def client(shop_dir):
    with run_shop(shop_dir) as url, httpx.Client(base_url=url) as client:
        yield client
