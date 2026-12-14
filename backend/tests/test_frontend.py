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

PAGES = ["index.html", "analyses.html", "incident.html", "login.html"]
APP_PAGES = ["index.html", "analyses.html", "incident.html"]  # pages that need a signed-in user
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


# --- Sign-in and roles in the browser (D-16) ---

def test_login_page_posts_only_to_the_api_and_keeps_no_token():
    source = (FRONTEND_DIR / "js" / "login.js").read_text(encoding="utf-8")
    assert "api.login(" in source


@pytest.mark.parametrize("script", JS_FILES, ids=lambda path: path.name)
def test_javascript_never_touches_cookies_or_browser_storage(script: Path):
    """The session cookie is HttpOnly; no script reads cookies or stores credentials (FR-29)."""
    source = script.read_text(encoding="utf-8")
    for forbidden in ("document.cookie", "localStorage", "sessionStorage"):
        assert forbidden not in source, f"{script.name} uses {forbidden}"


def test_redirect_after_sign_in_only_allows_pages_of_this_site():
    """Open-redirect guard: ?next= must be a local page name, never a URL."""
    source = (FRONTEND_DIR / "js" / "login.js").read_text(encoding="utf-8")
    match = re.search(r"const SAFE_NEXT_PAGE = /(.+)/;", source)
    assert match, "login.js must define SAFE_NEXT_PAGE"
    pattern = re.compile(match.group(1).replace("\\/", "/"))
    for good in ("index.html", "incident.html?id=4", "analyses.html?id=2&page=1"):
        assert pattern.fullmatch(good), good
    for bad in ("https://evil.example", "//evil.example/index.html", "javascript:alert(1)",
                "/\\evil.example", "index.html#x", "../index.html", "index.html?next=https://x"):
        assert not pattern.fullmatch(bad), bad


@pytest.mark.parametrize("page", APP_PAGES)
def test_app_pages_show_the_user_and_hide_changes_from_viewers(page: str):
    html = page_html(page)
    assert '<script src="js/session.js"></script>' in html
    assert 'id="sign-out"' in html and 'class="viewer-note"' in html
    assert "analyst-only" in html  # upload, status form or AI buttons


def test_viewer_controls_are_hidden_by_css():
    css = (FRONTEND_DIR / "css" / "styles.css").read_text(encoding="utf-8")
    assert 'body[data-role="viewer"] .analyst-only { display: none; }' in css


def test_ai_panel_labels_ai_and_fallback_text_differently():
    """AI-5: the user can always tell Gemini text from the rule-based fallback (FR-21)."""
    utils = (FRONTEND_DIR / "js" / "utils.js").read_text(encoding="utf-8")
    assert 'const FALLBACK_LABEL = "Fallback (AI unavailable)";' in utils
    assert 'output.source === "fallback"' in utils and "output.reason" in utils
    css = (FRONTEND_DIR / "css" / "styles.css").read_text(encoding="utf-8")
    assert ".ai-fallback" in css and ".ai-gemini" in css


def test_severity_chart_is_built_without_innerhtml_or_inline_styles():
    """Design polish: the chart uses DOM calls only; widths are set through the style property."""
    dashboard = (FRONTEND_DIR / "js" / "dashboard.js").read_text(encoding="utf-8")
    assert "renderSeverityChart(byId(\"severity-chart\")" in dashboard
    assert "fill.style.width" in dashboard and "innerHTML" not in dashboard
    index = (FRONTEND_DIR / "index.html").read_text(encoding="utf-8")
    assert 'id="severity-chart"' in index and "style=" not in index.split('id="severity-chart"')[1][:80]


def test_incident_page_shows_who_changed_the_status():
    """Audit line (SEC-03): the page shows who last changed the status, also right after a save."""
    source = (FRONTEND_DIR / "js" / "incident-detail.js").read_text(encoding="utf-8")
    assert 'if (incident.statusChangedBy) addField(fields, "Status changed by", incident.statusChangedBy);' in source
    assert "statusChangedBy: response.data.statusChangedBy" in source
