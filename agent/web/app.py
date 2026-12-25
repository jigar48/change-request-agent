"""The review page. The Approve button here is the only thing that records an approval."""

import secrets
from collections.abc import Callable
from pathlib import Path

from fastapi import BackgroundTasks, FastAPI, Form, HTTPException, Request
from fastapi.responses import FileResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from starlette.middleware.trustedhost import TrustedHostMiddleware

from agent.brain import BrainError
from agent.graph import Flow
from agent.jobs import resume
from agent.publish import PublishRefused, check_live_unchanged

HERE = Path(__file__).parent
ACTIVE = {"received", "in_progress", "publishing"}
STATUS_LABELS = {
    "received": "Received",
    "in_progress": "Working",
    "needs_info": "Needs an answer",
    "refused": "Refused",
    "blocked": "Blocked",
    "checks_failed": "Checks failed",
    "failed": "Failed",
    "ready": "Tested, not reviewable",
    "awaiting_approval": "Waiting for you",
    "publishing": "Publishing",
    "published": "Published",
    "rejected": "Rejected",
    "rolled_back": "Rolled back",
}
SCREENSHOTS = {
    f"{label}-{size}.png" for label in ("before", "after", "live") for size in ("desktop", "mobile")
}
HEADERS = {
    "Content-Security-Policy": "default-src 'none'; img-src 'self'; style-src 'self'; "
    "form-action 'self'; frame-ancestors 'none'; base-uri 'none'",
    "Referrer-Policy": "same-origin",
    "X-Content-Type-Options": "nosniff",
    "Cache-Control": "no-store",
}


def diff_lines(diff: str) -> list[tuple[str, str]]:
    kinds = {"+": "added", "-": "removed", "@": "place"}
    return [
        ("file" if line.startswith(("diff ", "index ", "--- ", "+++ ")) else kinds.get(line[:1], ""), line)
        for line in diff.splitlines()
    ]


def create_app(make_flow: Callable[[str | None], Flow]) -> FastAPI:
    """make_flow gets the mode of a request, or None for jobs that never call a model."""
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    # Refusing other host names stops a website from reaching this page through its own domain.
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["localhost", "127.0.0.1"])
    app.mount("/static", StaticFiles(directory=HERE / "static"), name="static")
    templates = Jinja2Templates(directory=HERE / "templates")
    templates.env.globals["labels"] = STATUS_LABELS
    # Forms must send this back. Other websites can't read it, so they can't press the buttons.
    token = secrets.token_urlsafe(32)
    base = make_flow(None)
    store = base.store

    @app.middleware("http")
    async def add_headers(request: Request, call_next):
        response = await call_next(request)
        response.headers.update(HEADERS)
        return response

    def find(request_id: str) -> dict:
        change = store.get(request_id)
        if change is None:
            raise HTTPException(404, "No such request")
        return change

    def show(request: Request, request_id: str, error: str = "", comment: str = ""):
        change = find(request_id)
        folder = base.screenshots(request_id)
        return templates.TemplateResponse(
            request,
            "request.html",
            {
                "change": change,
                "events": store.events(request_id),
                "diff": diff_lines(change["diff"] or ""),
                "screenshots": {name for name in SCREENSHOTS if (folder / name).is_file()},
                "refresh": change["status"] in ACTIVE,
                "token": token,
                "error": error,
                "comment": comment,
            },
            status_code=409 if error else 200,
        )

    @app.get("/")
    def request_list(request: Request):
        changes = store.all()
        return templates.TemplateResponse(
            request,
            "list.html",
            {"changes": changes, "refresh": any(c["status"] in ACTIVE for c in changes)},
        )

    @app.get("/requests/{request_id}")
    def request_page(request: Request, request_id: str):
        return show(request, request_id)

    @app.get("/requests/{request_id}/screenshots/{name}")
    def screenshot(request_id: str, name: str):
        path = base.screenshots(find(request_id)["id"]) / name
        if name not in SCREENSHOTS or not path.is_file():
            raise HTTPException(404, "No such screenshot")
        return FileResponse(path)

    @app.post("/requests/{request_id}/decision")
    def decide(
        request: Request,
        background: BackgroundTasks,
        request_id: str,
        action: str = Form(),
        commit_id: str = Form(),
        form_token: str = Form(),
        comment: str = Form(""),
    ):
        origin = request.headers.get("origin")
        if origin is not None and origin != f"http://{request.headers['host']}":
            raise HTTPException(403, "This form was sent from another website")
        change = find(request_id)
        if not secrets.compare_digest(form_token.encode(), token.encode()):
            return show(request, request_id, "This page was out of date. Check it and try again.", comment)

        flow, new_status, comment = base, "", comment.strip()
        try:
            if action == "approve":
                new_status = "publishing"
                check_live_unchanged(change, base.live)
                if not base.is_up(base.live_url):
                    raise PublishRefused(
                        f"{base.live_url} is not responding. Start it with: docker compose up --wait"
                    )
            elif action == "reject":
                new_status = "rejected"
            elif action == "request_changes":
                new_status = "in_progress"
                if not comment:
                    raise PublishRefused("Write a comment saying what should be different.")
                flow = make_flow(change["mode"])
            else:
                raise HTTPException(400, "Unknown action")
        except (PublishRefused, BrainError) as error:
            return show(request, request_id, str(error), comment)

        if not store.decide(request_id, commit_id, new_status, approve=action == "approve"):
            return show(request, request_id, "This request is no longer waiting for that decision.")
        background.add_task(resume, flow, request_id, action, comment)
        return RedirectResponse(f"/requests/{request_id}", status_code=303)

    return app
