from __future__ import annotations

import mimetypes

from fastapi.testclient import TestClient

from backend import server


def test_mimetypes_explicitly_registered_for_windows_webview2() -> None:
    assert mimetypes.guess_type("main.js")[0] in ("application/javascript", "text/javascript")
    assert mimetypes.guess_type("mod.mjs")[0] in ("application/javascript", "text/javascript")
    assert mimetypes.guess_type("base.css")[0] == "text/css"


def test_modular_frontend_assets_served_with_strict_mime_and_nocache() -> None:
    client = TestClient(server.app)

    r_html = client.get("/")
    assert r_html.status_code == 200
    assert '/css/base.css' in r_html.text
    assert '/css/components.css' in r_html.text
    assert '/css/layout.css' in r_html.text
    assert '<script type="module" src="/js/main.js"></script>' in r_html.text

    for css_name in ("base.css", "components.css", "layout.css"):
        resp = client.get(f"/css/{css_name}")
        assert resp.status_code == 200, f"Missing /css/{css_name}"
        assert resp.headers["content-type"].startswith("text/css")
        assert "no-cache" in resp.headers.get("cache-control", "")

    for js_name in (
        "store.js",
        "api.js",
        "audio_ui.js",
        "transcript_panel.js",
        "analysis_panel.js",
        "code_preview.js",
        "review_workbench.js",
        "modals.js",
        "main.js",
    ):
        resp = client.get(f"/js/{js_name}")
        assert resp.status_code == 200, f"Missing /js/{js_name}"
        assert resp.headers["content-type"].startswith("application/javascript")
        assert "no-cache" in resp.headers.get("cache-control", "")
