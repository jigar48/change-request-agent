"""Check a committed edit: run the shop tests, then compare its page with the live one."""

import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path

from playwright.sync_api import Browser, sync_playwright

from agent.config import ROOT
from agent.shop_server import clean_env, run_shop

SIZES = {"desktop": (1280, 800), "mobile": (375, 800)}
# Links are compared too, so that changing where a button leads counts as a change.
LINKS = "[...document.links].map(link => [link.innerText, link.getAttribute('href')])"


@dataclass
class CheckResult:
    test_output: str
    problems: list[str] = field(default_factory=list)

    @property
    def passed(self) -> bool:
        return not self.problems


def run_checks(
    live: Path, copy: Path, page: str, expected_text: str, screenshots: Path
) -> CheckResult:
    tests_passed, output = run_shop_tests(copy)
    result = CheckResult(output)
    if not tests_passed:
        result.problems.append("The shop tests failed")
    result.problems += compare_pages(live, copy, page, expected_text, screenshots)
    return result


def run_shop_tests(copy: Path) -> tuple[bool, str]:
    """Run this project's shop tests against the copy. The copy contains no tests of its own."""
    result = subprocess.run(
        [sys.executable, "-m", "pytest", "tests/shop", "-v", "--tb=short", "--color=no",
         "-p", "no:cacheprovider"],
        cwd=ROOT,
        env=clean_env(SHOP_DIR=str(copy.resolve())),
        capture_output=True,
        text=True,
        timeout=120,
    )
    return result.returncode == 0, result.stdout + result.stderr


def compare_pages(
    live: Path, copy: Path, page: str, expected_text: str, screenshots: Path
) -> list[str]:
    """Save before/after screenshots and return what is wrong with the change, if anything."""
    screenshots.mkdir(parents=True, exist_ok=True)
    with run_shop(live) as live_url, run_shop(copy) as copy_url, sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        before = visit(browser, live_url, page, screenshots, "before")
        after = visit(browser, copy_url, page, screenshots, "after")
        browser.close()

    if after["status"] != 200:
        return [f"{page} returned {after['status']} on the test copy"]
    expected = " ".join(expected_text.split())
    if expected:
        # Counting, not just finding, so text that was already on the page proves nothing.
        if after["text"].count(expected) <= before["text"].count(expected):
            return [f"New text {expected!r} is not visible on {page}"]
    elif after["images"] == before["images"] and after["links"] == before["links"]:
        return [f"{page} looks the same as before"]
    return []


def check_live(live: Path, url: str, page: str, expected_text: str, screenshots: Path) -> list[str]:
    """The quick check after publishing: the shop tests, then the page on the real site."""
    problems = [] if run_shop_tests(live)[0] else ["The shop tests failed on the live shop"]
    screenshots.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        shown = visit(browser, url, page, screenshots, "live")
        browser.close()
    if shown["status"] != 200:
        problems.append(f"{page} returned {shown['status']} on the live site")
    elif " ".join(expected_text.split()) not in shown["text"]:
        problems.append(f"New text {expected_text!r} is not visible on the live site")
    return problems


def visit(browser: Browser, url: str, page: str, screenshots: Path, label: str) -> dict:
    images = {}
    for size, (width, height) in SIZES.items():
        context = browser.new_context(
            viewport={"width": width, "height": height}, reduced_motion="reduce"
        )
        # Pages may load only from the shop itself, never from other websites.
        context.route(
            "**/*",
            lambda route: route.continue_()
            if route.request.url.startswith(f"{url}/")
            else route.abort(),
        )
        tab = context.new_page()
        response = tab.goto(url + page)
        images[size] = tab.screenshot(
            path=screenshots / f"{label}-{size}.png", full_page=True, animations="disabled"
        )
        text = " ".join(tab.inner_text("body").split())
        links = tab.evaluate(LINKS)
        context.close()
    return {"status": response.status, "text": text, "links": links, "images": images}
