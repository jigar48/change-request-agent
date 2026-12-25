"""Demo shop. Content and templates are read on every request, so edits show on refresh."""

import json
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles
from jinja2 import FileSystemLoader, StrictUndefined
from jinja2.sandbox import ImmutableSandboxedEnvironment
from starlette.exceptions import HTTPException as StarletteHTTPException

ROOT = Path(__file__).resolve().parent.parent

# Templates can be edited by an AI agent, so they run in Jinja's sandbox:
# a normal Jinja environment lets a template reach arbitrary Python code.
env = ImmutableSandboxedEnvironment(
    loader=FileSystemLoader(ROOT / "templates"),
    autoescape=True,
    undefined=StrictUndefined,
)

app = FastAPI(title="Demo shop", docs_url=None, redoc_url=None, openapi_url=None)
app.mount("/static", StaticFiles(directory=ROOT / "static"), name="static")


def load_site() -> dict:
    return json.loads((ROOT / "content" / "site.json").read_text(encoding="utf-8"))


def render(template: str, status_code: int = 200, **context) -> HTMLResponse:
    site = load_site()

    def money(amount) -> str:
        return f"{site['shop']['currency_symbol']}{amount:,.2f}"

    html = env.get_template(template).render(site=site, money=money, **context)
    return HTMLResponse(html, status_code=status_code)


@app.get("/")
def home():
    return render("home.html")


@app.get("/products")
def product_list():
    return render("products.html")


@app.get("/products/{slug}")
def product_detail(slug: str):
    for product in load_site()["products"]:
        if product["slug"] == slug:
            return render("product.html", product=product)
    raise HTTPException(status_code=404)


@app.get("/contact")
def contact():
    return render("contact.html")


@app.exception_handler(StarletteHTTPException)
def http_error(request: Request, exc: StarletteHTTPException):
    if exc.status_code == 404:
        return render("404.html", status_code=404)
    return HTMLResponse(str(exc.detail), status_code=exc.status_code)
