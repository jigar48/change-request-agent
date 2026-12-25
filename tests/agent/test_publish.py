"""Approval, publishing and rollback."""

import json
import re

import pytest
from fastapi.testclient import TestClient

from agent.checks import check_live
from agent.git import git
from agent.jobs import recover, resume
from agent.publish import PublishRefused, publish
from agent.shop_server import run_shop
from agent.store import Store
from agent.web.app import create_app

BANNER_REQUEST = "Change the homepage banner to 20% OFF."


def head(repo):
    return git(repo, "rev-parse", "HEAD").strip()


def banner(shop):
    site = json.loads((shop / "content" / "site.json").read_text(encoding="utf-8"))
    return site["banner"]["title"]


def kinds(store, request):
    return [event["kind"] for event in store.events(request["id"])]


@pytest.fixture
def waiting(send):
    request = send(BANNER_REQUEST)
    assert request["status"] == "awaiting_approval"
    return request


@pytest.fixture
def review(make_flow, store):
    """Press a button on the review page and return the response and the saved request."""

    class Review:
        def __init__(self, **replacements):
            app = create_app(lambda mode: make_flow(**replacements))
            self.client = TestClient(app, base_url="http://localhost")

        def press(self, request, action, comment="", headers=None, **fields):
            page = self.client.get(f"/requests/{request['id']}").text
            token = re.search(r'name="form_token" value="([^"]+)"', page)
            form = {
                "action": action,
                "comment": comment,
                "commit_id": request["tested_commit"],
                "form_token": token[1] if token else "none",
                **fields,
            }
            response = self.client.post(
                f"/requests/{request['id']}/decision", data=form, headers=headers
            )
            return response, store.get(request["id"])

    return Review


def test_approve_publishes_the_exact_tested_commit(waiting, review, live, store):
    response, request = review().press(waiting, "approve")
    assert response.status_code == 200
    assert request["status"] == "published"
    assert head(live) == waiting["tested_commit"]
    assert banner(live) == "20% OFF"
    assert git(live, "status", "--porcelain") == ""
    assert kinds(store, request)[-3:] == ["approved", "merged", "published"]


def test_reply_has_the_summary_and_link_and_is_only_shown(waiting, review):
    response, request = review().press(waiting, "approve")
    assert waiting["summary"] in request["client_reply"]
    assert "http://localhost:8000/" in request["client_reply"]
    assert "Nothing has been sent" in response.text


def test_reject_leaves_live_untouched(waiting, review, live, store):
    before = head(live)
    _, request = review().press(waiting, "reject")
    assert request["status"] == "rejected"
    assert (head(live), banner(live)) == (before, "New season, new shelves")
    assert not store.is_approved(request["id"], waiting["tested_commit"])


def test_request_changes_makes_a_new_version_that_needs_its_own_approval(
    waiting, review, live, store
):
    page = review()
    comment = "Change the homepage banner to 25% OFF."
    _, second = page.press(waiting, "request_changes", comment)
    assert second["status"] == "awaiting_approval"
    assert second["branch"] == f"request/{waiting['id']}-2"
    assert second["tested_commit"] != waiting["tested_commit"]
    assert banner(live) == "New season, new shelves"

    # The old page still shows the first version, so its Approve button must not work.
    response, request = page.press(waiting, "approve")
    assert response.status_code == 409
    assert request["status"] == "awaiting_approval"

    _, request = page.press(second, "approve")
    assert request["status"] == "published"
    assert banner(live) == "25% OFF"


def test_request_changes_needs_a_comment(waiting, review):
    response, request = review().press(waiting, "request_changes", "  ")
    assert response.status_code == 409
    assert request["status"] == "awaiting_approval"


@pytest.mark.parametrize("result", ["problem", "crash"])
def test_failed_live_check_rolls_back(waiting, review, live, store, result):
    seen = []

    def failing_check(live, *args):
        seen.append(banner(live))
        if result == "crash":
            raise RuntimeError("browser crashed")
        return ["The page is broken"]

    before = head(live)
    _, request = review(check_live=failing_check).press(waiting, "approve")
    assert seen == ["20% OFF"]  # it really was live when the check ran
    assert request["status"] == "rolled_back"
    assert (head(live), banner(live)) == (before, "New season, new shelves")
    assert git(live, "status", "--porcelain") == ""
    assert request["client_reply"] is None
    assert kinds(store, request)[-2:] == ["merged", "rolled_back"]


def test_real_live_check_publishes_a_good_change(waiting, review, live):
    with run_shop(live) as url:
        _, request = review(check_live=check_live, live_url=url).press(waiting, "approve")
    assert request["status"] == "published"
    assert (live.parent / "screenshots" / request["id"] / "live-desktop.png").is_file()


def test_real_live_check_rolls_back_when_the_site_does_not_show_the_change(
    waiting, review, live, tmp_path
):
    from scripts.setup_live import setup_live

    before = head(live)
    setup_live(tmp_path / "stale")
    with run_shop(tmp_path / "stale") as url:  # the site keeps serving an old version
        _, request = review(check_live=check_live, live_url=url).press(waiting, "approve")
    assert request["status"] == "rolled_back"
    assert "not visible on the live site" in request["reason"]
    assert head(live) == before


def test_waiting_approval_survives_a_restart(waiting, make_flow, live, store):
    # A new store, flow and page, sharing nothing with the first ones but the files.
    fresh = Store(store.path)
    flow = make_flow()
    flow.store = fresh
    recover(flow)
    assert fresh.get(waiting["id"])["status"] == "awaiting_approval"
    page = TestClient(create_app(lambda mode: flow), base_url="http://localhost")
    token = re.search(
        r'name="form_token" value="([^"]+)"', page.get(f"/requests/{waiting['id']}").text
    )[1]
    page.post(
        f"/requests/{waiting['id']}/decision",
        data={"action": "approve", "commit_id": waiting["tested_commit"], "form_token": token},
    )
    assert fresh.get(waiting["id"])["status"] == "published"
    assert banner(live) == "20% OFF"


@pytest.mark.parametrize("stopped", ["before the merge", "during the live check"])
@pytest.mark.parametrize(("problems", "status"), [([], "published"), (["broken"], "rolled_back")])
def test_stop_while_publishing_is_finished_on_the_next_start(
    waiting, make_flow, live, store, stopped, problems, status
):
    before = head(live)
    assert store.decide(waiting["id"], waiting["tested_commit"], "publishing", approve=True)
    if stopped == "during the live check":

        def power_cut(*args):
            raise KeyboardInterrupt

        with pytest.raises(KeyboardInterrupt):
            resume(make_flow(check_live=power_cut), waiting["id"], "approve")
        assert head(live) == waiting["tested_commit"]

    recover(make_flow(check_live=lambda *args: problems))
    assert store.get(waiting["id"])["status"] == status
    assert head(live) == (before if problems else waiting["tested_commit"])


def test_stop_while_working_is_reported(make_flow, store):
    store.create("abc", BANNER_REQUEST, "mock")
    store.update("abc", status="in_progress")
    recover(make_flow())
    assert store.get("abc")["status"] == "failed"


def test_nothing_is_published_without_a_recorded_approval(waiting, make_flow, live, store):
    before = head(live)
    with pytest.raises(PublishRefused, match="no approval"):
        publish(store, live, waiting["id"])
    # Even if something resumes the flow with "approve", bypassing the page.
    resume(make_flow(), waiting["id"], "approve")
    assert store.get(waiting["id"])["status"] == "failed"
    assert head(live) == before


def test_a_branch_changed_after_approval_is_not_published(waiting, make_flow, live, store):
    before = head(live)
    store.decide(waiting["id"], waiting["tested_commit"], "publishing", approve=True)
    test_copy = live.parent / "test"
    (test_copy / "content" / "extra.txt").write_text("x", encoding="utf-8")
    git(test_copy, "add", "--all")
    git(test_copy, "commit", "--quiet", "-m", "sneaky")
    resume(make_flow(), waiting["id"], "approve")
    assert "branch has changed" in store.get(waiting["id"])["reason"]
    assert head(live) == before


def test_second_request_is_refused_after_live_moves_on(send, review):
    first, second = send(BANNER_REQUEST), send("Change the homepage banner to Free delivery")
    page = review()
    assert page.press(first, "approve")[1]["status"] == "published"
    response, request = page.press(second, "approve")
    assert response.status_code == 409
    assert "has changed since" in response.text
    assert request["status"] == "awaiting_approval"


def test_approve_is_refused_while_the_site_is_down(waiting, review, live):
    before = head(live)
    response, request = review(is_up=lambda url: False).press(waiting, "approve")
    assert response.status_code == 409
    assert "not responding" in response.text
    assert (request["status"], head(live)) == ("awaiting_approval", before)


def test_a_second_click_does_nothing(waiting, review, store):
    page = review()
    page.press(waiting, "reject")
    response, request = page.press(waiting, "approve")
    assert response.status_code == 409
    assert request["status"] == "rejected"


def test_other_websites_cannot_approve(waiting, review, store):
    page = review()
    response, _ = page.press(waiting, "approve", headers={"Origin": "http://evil.example"})
    assert response.status_code == 403
    response, _ = page.press(waiting, "approve", form_token="guess")
    assert response.status_code == 409
    response, _ = page.press(waiting, "approve", headers={"Host": "evil.example"})
    assert response.status_code == 400
    assert store.get(waiting["id"])["status"] == "awaiting_approval"


def test_client_text_is_escaped_and_scripts_are_forbidden(send, review):
    request = send("<script>alert(1)</script> make it nicer")
    client = review().client
    for path in ("/", f"/requests/{request['id']}"):
        response = client.get(path)
        assert "<script>" not in response.text
        assert "default-src 'none'" in response.headers["content-security-policy"]


def test_only_known_screenshots_are_served(waiting, review):
    client = review().client
    for name in ("agent.db", "..%2f..%2fagent.db", "after-desktop.png"):
        assert client.get(f"/requests/{waiting['id']}/screenshots/{name}").status_code == 404
    assert client.get("/requests/nope").status_code == 404
