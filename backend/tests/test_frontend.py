"""Frontend structure checks (D-11) and static serving (D-12).

These tests do not need a database: they check that FastAPI serves the dashboard,
that every file a page references exists, and that the JavaScript follows the
project's safety rules (no innerHTML, one place that calls the API).
"""
import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend.app.config import Settings
from backend.app.main import FRONTEND_DIR, create_app

# Never connected to in these tests; contains no real credentials.
UNUSED_DATABASE_URL = "postgresql://cyberguard:unused@127.0.0.1:1/cyberguard_test"

PAGES = ["index.html", "analyses.html", "incident.html"]
JS_FILES = sorted((FRONTEND_DIR / "js").glob("*.js"))


@pytest.fixture
def client(tmp_path: Path) -> TestClient:
    settings = Settings(database_url=UNUSED_DATABASE_URL, test_database_url=UNUSED_DATABASE_URL,
                        log_dir=tmp_path)
    return TestClient(create_app(settings))


def page_html(name: str) -> str:
    return (FRONTEND_DIR / name).read_text(encoding="utf-8")


def referenced_files(html: str):
    """Local files a page loads with <script src> or <link href>."""
    return re.findall(r'<script src="([^"]+)"', html) + re.findall(r'<link rel="stylesheet" href="([^"]+)"', html)


# --- Static serving ---

def test_root_serves_the_dashboard(client: TestClient):
    response = client.get("/")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/html")
    assert 'id="upload-form"' in response.text


@pytest.mark.parametrize("page", PAGES)
def test_every_page_is_served(client: TestClient, page: str):
    response = client.get(f"/{page}")
    assert response.status_code == 200
    assert "<title>CyberGuard" in response.text


@pytest.mark.parametrize("page", PAGES)
def test_every_file_a_page_references_exists_and_is_served(client: TestClient, page: str):
    files = referenced_files(page_html(page))
    assert files, f"{page} loads no CSS or JavaScript"
    for path in files:
        assert (FRONTEND_DIR / path).is_file(), f"{page} references missing file {path}"
        assert client.get(f"/{path}").status_code == 200


def test_unknown_api_path_still_returns_json_404(client: TestClient):
    response = client.get("/api/v1/does-not-exist")
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "NOT_FOUND"


def test_unknown_page_returns_json_404(client: TestClient):
    response = client.get("/missing-page.html")
    assert response.status_code == 404
    assert response.json()["success"] is False


def test_docs_still_available(client: TestClient):
    assert client.get("/docs").status_code == 200


# --- Page structure ---

@pytest.mark.parametrize("page", PAGES)
def test_pages_have_language_viewport_and_security_policy(page: str):
    html = page_html(page)
    assert '<html lang="en">' in html
    assert 'name="viewport"' in html
    assert 'http-equiv="Content-Security-Policy"' in html
    assert "script-src 'self'" in html


@pytest.mark.parametrize("page", PAGES)
def test_pages_have_no_inline_scripts_styles_or_external_links(page: str):
    html = page_html(page)
    assert re.search(r"<script>(?!</script>)", html) is None, "inline <script> found"
    assert " style=" not in html and "<style" not in html, "inline style found"
    assert not re.search(r"\son[a-z]+=", html), "inline event handler found (e.g. onclick=)"
    assert "http://" not in html and "https://" not in html, "external link found (must work offline)"


@pytest.mark.parametrize("page", PAGES)
def test_every_element_id_used_by_the_page_scripts_exists(page: str):
    html = page_html(page)
    ids_in_page = set(re.findall(r'id="([^"]+)"', html))
    for script in referenced_files(html):
        if not script.endswith(".js"):
            continue
        source = (FRONTEND_DIR / script).read_text(encoding="utf-8")
        for element_id in re.findall(r'byId\("([^"]+)"\)', source):
            assert element_id in ids_in_page, f"{script} uses #{element_id}, missing in {page}"


@pytest.mark.parametrize("page", PAGES)
def test_form_fields_have_labels(page: str):
    html = page_html(page)
    labelled = set(re.findall(r'<label for="([^"]+)"', html))
    for field_id in re.findall(r'<(?:input|select)[^>]*\bid="([^"]+)"', html):
        assert field_id in labelled, f"#{field_id} in {page} has no <label>"


# --- JavaScript safety rules ---

@pytest.mark.parametrize("script", JS_FILES, ids=lambda path: path.name)
def test_javascript_never_inserts_html(script: Path):
    """Log content is attacker-controlled, so it must only ever be set as text (XSS)."""
    source = script.read_text(encoding="utf-8")
    for forbidden in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write", "eval("):
        assert forbidden not in source, f"{script.name} uses {forbidden}"


@pytest.mark.parametrize("script", JS_FILES, ids=lambda path: path.name)
def test_only_api_js_calls_the_backend(script: Path):
    source = script.read_text(encoding="utf-8")
    if script.name != "api.js":
        assert "fetch(" not in source, f"{script.name} calls fetch; use api.js"
    assert "http://" not in source and "https://" not in source, f"{script.name} has an absolute URL"


def test_browser_upload_limit_matches_the_backend():
    source = (FRONTEND_DIR / "js" / "upload.js").read_text(encoding="utf-8")
    assert "5 * 1024 * 1024" in source
    assert Settings(database_url=UNUSED_DATABASE_URL).max_upload_bytes == 5 * 1024 * 1024
