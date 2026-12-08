"""The HTML pages and static files. Page content is filled in by JavaScript
from the API, so these tests check that every page renders, highlights the
right navigation item, and points at assets that actually exist."""
import re

import pytest

PAGES = [
    ("/", "dashboard", "Dashboard"),
    ("/history", "transactions", "Transactions"),
    ("/add", "add", "Add transaction"),
    ("/edit/7", "transactions", "Edit transaction"),
    ("/budgets", "budgets", "Budgets"),
    ("/reports", "reports", "Reports"),
]


@pytest.mark.parametrize("url, current, title", PAGES)
def test_page_renders(client, url, current, title):
    res = client.get(url)
    assert res.status_code == 200
    assert res.headers["content-type"].startswith("text/html")
    html = res.text
    assert f"<title>{title} - Hisaab Kitaab</title>" in html
    assert "/static/css/style.css" in html and "/static/js/script.js" in html
    # exactly one nav item is marked as the current page
    assert html.count('aria-current="page"') == 1


@pytest.mark.parametrize("url, current, title", PAGES)
def test_navigation_marks_the_right_page(client, url, current, title):
    html = client.get(url).text
    nav_hrefs = {
        "dashboard": 'href="/"', "transactions": 'href="/history"', "add": 'href="/add"',
        "budgets": 'href="/budgets"', "reports": 'href="/reports"',
    }
    match = re.search(r'<a href="([^"]+)" aria-current="page">', html)
    assert match and f'href="{match.group(1)}"' == nav_hrefs[current]


def test_edit_page_carries_the_transaction_id(client):
    html = client.get("/edit/42").text
    assert 'data-edit-id="42"' in html
    assert "Save changes" in html


def test_add_page_has_no_edit_id(client):
    html = client.get("/add").text
    assert "data-edit-id" not in html
    assert 'id="tx-form"' in html


def test_edit_page_rejects_non_numeric_id(client):
    assert client.get("/edit/abc").status_code == 422


def test_unknown_page_is_404(client):
    assert client.get("/nope").status_code == 404


def test_json_api_is_unaffected_by_pages(client):
    # /transactions is the API; /history is the page.
    assert client.get("/transactions").headers["content-type"] == "application/json"
    assert client.get("/docs").status_code == 200


@pytest.mark.parametrize("path, content_type", [
    ("/static/css/style.css", "text/css"),
    ("/static/js/script.js", "javascript"),
    ("/static/images/favicon.svg", "image/svg+xml"),
    ("/static/fonts/plex-sans-latin-400.woff2", "font/woff2"),
    ("/static/fonts/tiro-wordmark.woff2", "font/woff2"),
])
def test_static_files_are_served(client, path, content_type):
    res = client.get(path)
    assert res.status_code == 200
    assert content_type in res.headers["content-type"]


def test_every_font_referenced_in_css_exists(client):
    css = client.get("/static/css/style.css").text
    urls = set(re.findall(r"url\((/static/[^)]+)\)", css))
    assert urls, "expected @font-face rules"
    for url in urls:
        assert client.get(url).status_code == 200, f"missing {url}"
