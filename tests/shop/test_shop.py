"""Checks that must hold for any copy of the shop, whatever its content says."""

from urllib.parse import urldefrag, urljoin, urlsplit

import pytest
from bs4 import BeautifulSoup


def get_page(client, path: str) -> BeautifulSoup:
    response = client.get(path)
    assert response.status_code == 200, f"{path} returned {response.status_code}"
    return BeautifulSoup(response.text, "html.parser")


def text_of(page: BeautifulSoup, test_id: str) -> str:
    element = page.find(attrs={"data-testid": test_id})
    assert element is not None, f"{test_id} is missing from the page"
    return element.get_text(" ", strip=True)


def expected_price(site: dict, product: dict) -> str:
    return f"{site['shop']['currency_symbol']}{product['price']:,.2f}"


@pytest.mark.parametrize("path", ["/", "/products", "/contact"])
def test_page_loads(client, path):
    assert get_page(client, path).find("h1")


def test_every_product_page_loads(client, site):
    assert site["products"]
    for product in site["products"]:
        page = get_page(client, f"/products/{product['slug']}")
        assert page.find("h1").get_text(strip=True) == product["name"]


def test_unknown_pages_return_404(client):
    assert client.get("/no-such-page").status_code == 404
    assert client.get("/products/no-such-product").status_code == 404


def test_banner_shows_on_home_page(client, site):
    banner = text_of(get_page(client, "/"), "banner")
    assert site["banner"]["title"].strip()
    for key in ("title", "text", "button_label"):
        assert site["banner"][key] in banner


def test_product_list_prices_match_site_json(client, site):
    page = get_page(client, "/products")
    for product in site["products"]:
        assert text_of(page, f"price-{product['slug']}") == expected_price(site, product)


def test_product_page_prices_match_site_json(client, site):
    for product in site["products"]:
        page = get_page(client, f"/products/{product['slug']}")
        assert text_of(page, f"price-{product['slug']}") == expected_price(site, product)


def test_home_page_prices_match_site_json(client, site):
    page = get_page(client, "/")
    prices = {f"price-{p['slug']}": expected_price(site, p) for p in site["products"]}
    shown = page.find_all(attrs={"data-testid": lambda v: v and v.startswith("price-")})
    assert shown
    for element in shown:
        assert element.get_text(strip=True) == prices[element["data-testid"]]


def test_contact_details_match_site_json(client, site):
    contact = text_of(get_page(client, "/contact"), "contact")
    for value in site["contact"].values():
        assert value in contact


def test_no_broken_internal_links(client, site):
    """Crawl from the home page and request every internal link, image and stylesheet."""
    host = client.base_url.host
    queue, seen, broken = [("/", "start")], set(), []
    while queue:
        path, found_on = queue.pop()
        if path in seen:
            continue
        seen.add(path)
        response = client.get(path)
        if response.status_code != 200:
            broken.append(f"{path} (linked from {found_on}): {response.status_code}")
            continue
        if "text/html" not in response.headers["content-type"]:
            continue
        page = BeautifulSoup(response.text, "html.parser")
        for element in page.find_all(["a", "link", "img", "script"]):
            target = element.get("href") or element.get("src")
            if not target:
                continue
            url = urlsplit(urldefrag(urljoin(str(response.url), target)).url)
            if url.scheme in ("http", "https") and url.hostname == host:
                queue.append((url.path or "/", path))
    assert not broken, "Broken links:\n" + "\n".join(broken)
    for product in site["products"]:
        assert f"/products/{product['slug']}" in seen, f"Nothing links to {product['slug']}"
