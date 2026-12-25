"""The setup script, and what an edit to a set-up shop does."""

import json
import subprocess

import httpx
import pytest

from agent.shop_server import run_shop
from scripts.setup_live import setup_live


def git(cwd, *args) -> str:
    return subprocess.run(
        ["git", *args], cwd=cwd, check=True, capture_output=True, text=True
    ).stdout.strip()


@pytest.fixture
def live(tmp_path):
    target = tmp_path / "workspace" / "live"
    setup_live(target)
    return target


def test_creates_a_clean_separate_git_repo(live):
    assert git(live, "rev-parse", "--show-toplevel") == str(live.resolve())
    assert git(live, "rev-list", "--count", "HEAD") == "1"
    assert git(live, "status", "--porcelain") == ""
    assert git(live, "log", "-1", "--format=%an <%ae>") == "Demo Shop <demo@shop.example>"


def test_starts_with_eight_products(live):
    site = json.loads((live / "content" / "site.json").read_text(encoding="utf-8"))
    assert len(site["products"]) == 8


def test_refuses_to_overwrite_without_reset(live):
    marker = live / "content" / "marker.txt"
    marker.write_text("keep me", encoding="utf-8")
    with pytest.raises(FileExistsError):
        setup_live(live)
    assert marker.exists()


def test_reset_starts_again(live):
    marker = live / "content" / "marker.txt"
    marker.write_text("remove me", encoding="utf-8")
    setup_live(live, reset=True)
    assert not marker.exists()
    assert git(live, "status", "--porcelain") == ""


def test_banner_edit_shows_without_restart(live):
    path = live / "content" / "site.json"
    with run_shop(live) as url:
        assert "20% OFF" not in httpx.get(url).text
        site = json.loads(path.read_text(encoding="utf-8"))
        site["banner"]["title"] = "20% OFF"
        path.write_text(json.dumps(site), encoding="utf-8")
        assert "20% OFF" in httpx.get(url).text


def test_templates_cannot_reach_python_internals(live):
    probe = "{{ money.__globals__ }}"
    (live / "templates" / "contact.html").write_text(probe, encoding="utf-8")
    with run_shop(live) as url:
        response = httpx.get(f"{url}/contact")
    assert response.status_code == 500
    assert "ROOT" not in response.text
