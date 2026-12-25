"""The real checks: the shop tests and a real browser."""

import hashlib

import pytest

from agent.checks import compare_pages, run_checks, run_shop_tests
from agent.config import ROOT
from agent.worktree import create_test_copy


@pytest.fixture
def copy(live, test_path):
    return create_test_copy(live, test_path, "abc123").path


def replace(root, path, old, new):
    file = root / path
    text = file.read_text(encoding="utf-8")
    assert old in text
    file.write_text(text.replace(old, new), encoding="utf-8")


def hash_of_tests():
    files = sorted((ROOT / "tests").rglob("*.py"))
    return hashlib.sha256(b"".join(file.read_bytes() for file in files)).hexdigest()


def test_good_request_passes_and_saves_four_screenshots(send, live):
    request = send("Change the homepage banner to 20% OFF.", check=run_checks)
    assert (request["status"], request["attempts"]) == ("awaiting_approval", 1)
    assert "11 passed" in request["test_output"]
    images = sorted((live.parent / "screenshots" / request["id"]).iterdir())
    assert [image.name for image in images] == [
        "after-desktop.png", "after-mobile.png", "before-desktop.png", "before-mobile.png"
    ]
    assert images[0].read_bytes() != images[2].read_bytes()


def test_broken_link_is_blocked_and_the_tests_are_untouched(send):
    tests_before = hash_of_tests()
    request = send("Change the banner button link to /sale", check=run_checks)
    assert (request["status"], request["attempts"]) == ("checks_failed", 3)
    assert "/sale (linked from /): 404" in request["test_output"]
    assert hash_of_tests() == tests_before


def test_shop_tests_do_not_see_the_api_key(copy, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "should-not-leak")
    replace(copy, "app/main.py", "ROOT = ", "import os\nassert 'ANTHROPIC_API_KEY' not in os.environ\nROOT = ")
    assert run_shop_tests(copy)[0]


@pytest.mark.parametrize(
    ("edit", "expected_text", "problem"),
    [
        (None, "20% OFF", "not visible"),
        (None, "New season", "not visible"),  # already on the live page
        (None, "", "looks the same"),
        (("templates/home.html", "{{ site.banner.title }}", "<i hidden>SALE</i>"), "SALE", "not visible"),
        (("templates/home.html", "{{ site.banner.title }}", "{{ nope }}"), "SALE", "returned 500"),
        (("static/style.css", "--banner: #1f4d4a", "--banner: #7a1f3d"), "", None),
        (("content/site.json", '"button_link": "/products"', '"button_link": "/contact"'), "", None),
    ],
)
def test_page_comparison(live, copy, tmp_path, edit, expected_text, problem):
    if edit:
        replace(copy, *edit)
    problems = compare_pages(live, copy, "/", expected_text, tmp_path / "shots")
    if problem:
        assert problem in problems[0]
    else:
        assert problems == []
