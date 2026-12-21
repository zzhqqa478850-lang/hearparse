from __future__ import annotations

from typing import Any, Dict, List

import httpx
import pytest
from fastapi.testclient import TestClient

from backend import server
from backend.paths import GITHUB_PAGES_LATEST_URL, GITHUB_RELEASES_API_URL, GITHUB_RELEASES_URL


class _FakeResponse:
    def __init__(
        self,
        status_code: int = 200,
        json_data: Any = None,
        headers: Dict[str, str] | None = None,
        text: str = "",
    ) -> None:
        self.status_code = status_code
        self._json_data = json_data
        self.headers = {k.lower(): v for k, v in (headers or {}).items()}
        self.text = text

    def json(self) -> Any:
        if isinstance(self._json_data, Exception):
            raise self._json_data
        return self._json_data


def _install_fake_httpx(monkeypatch: pytest.MonkeyPatch, routes: Dict[str, Any], calls: List[str]) -> None:
    class _FakeAsyncClient:
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            pass

        async def __aenter__(self) -> "_FakeAsyncClient":
            return self

        async def __aexit__(self, *args: Any) -> None:
            return None

        async def get(self, url: str, **kwargs: Any) -> _FakeResponse:
            return await self.request("GET", url, **kwargs)

        async def request(self, method: str, url: str, **kwargs: Any) -> _FakeResponse:
            calls.append(f"{method} {url}")
            handler = routes.get(url)
            if callable(handler):
                res = handler(method, url, kwargs)
            else:
                res = handler
            if isinstance(res, Exception):
                raise res
            if res is None:
                return _FakeResponse(status_code=404)
            return res

    monkeypatch.setattr(httpx, "AsyncClient", _FakeAsyncClient)


@pytest.fixture(autouse=True)
def _reset_update_state(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("HEARPARSE_DISABLE_UPDATE_CHECK", raising=False)
    server._update_cache["ts"] = 0.0
    server._update_cache["data"] = None
    server._notified_update_version = ""
    server.set_update_notifier(None)
    monkeypatch.setitem(server.workspace_mgr.config, "dismissed_update_version", "")


@pytest.mark.asyncio
async def test_tier1_pages_manifest_succeeds_without_hitting_github_api(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(server, "get_version", lambda: "1.4.0")
    calls: List[str] = []
    _install_fake_httpx(
        monkeypatch,
        {
            GITHUB_PAGES_LATEST_URL: _FakeResponse(
                200,
                {
                    "schema": 1,
                    "version": "1.4.1",
                    "release_name": "听析 HearParse v1.4.1",
                    "published_at": "2026-12-21",
                    "notes": "三级免限流更新通知加固",
                    "release_url": "https://github.com/zzhqqa478850-lang/hearparse/releases/tag/v1.4.1",
                },
            ),
        },
        calls,
    )

    notified: List[Dict[str, Any]] = []
    server.set_update_notifier(notified.append)

    res = await server._fetch_latest_release(force=False)
    assert res["checked"] is True
    assert res["source"] == "pages"
    assert res["has_update"] is True
    assert res["latest_version"] == "1.4.1"
    assert res["release_notes"] == "三级免限流更新通知加固"
    assert calls == [f"GET {GITHUB_PAGES_LATEST_URL}"]
    assert len(notified) == 1

    # Second check should hit 6h cache and NOT re-trigger tray notification
    res2 = await server._fetch_latest_release(force=False)
    assert res2["latest_version"] == "1.4.1"
    assert len(calls) == 1
    assert len(notified) == 1


@pytest.mark.asyncio
async def test_tier2_github_redirect_bypasses_api_rate_limit(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(server, "get_version", lambda: "1.3.0")
    calls: List[str] = []
    _install_fake_httpx(
        monkeypatch,
        {
            GITHUB_PAGES_LATEST_URL: _FakeResponse(404),
            GITHUB_RELEASES_URL: _FakeResponse(
                302,
                headers={"Location": "https://github.com/zzhqqa478850-lang/hearparse/releases/tag/v1.4.1"},
            ),
            GITHUB_RELEASES_API_URL: _FakeResponse(403, text='{"message":"API rate limit exceeded"}'),
        },
        calls,
    )

    res = await server._fetch_latest_release(force=False)
    assert res["checked"] is True
    assert res["source"] == "github_redirect"
    assert res["has_update"] is True
    assert res["latest_version"] == "1.4.1"
    assert res["release_url"] == "https://github.com/zzhqqa478850-lang/hearparse/releases/tag/v1.4.1"
    assert all(GITHUB_RELEASES_API_URL not in c for c in calls)


@pytest.mark.asyncio
async def test_force_check_picks_newer_redirect_if_pages_cdn_is_stale(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(server, "get_version", lambda: "1.4.1")
    calls: List[str] = []
    _install_fake_httpx(
        monkeypatch,
        {
            GITHUB_PAGES_LATEST_URL: _FakeResponse(200, {"version": "1.4.1"}),
            GITHUB_RELEASES_URL: _FakeResponse(
                302,
                headers={"Location": "https://github.com/zzhqqa478850-lang/hearparse/releases/tag/v1.4.2"},
            ),
        },
        calls,
    )

    res = await server._fetch_latest_release(force=True)
    assert res["checked"] is True
    assert res["source"] == "github_redirect"
    assert res["has_update"] is True
    assert res["latest_version"] == "1.4.2"


@pytest.mark.asyncio
async def test_all_tiers_fail_with_api_rate_limit_does_not_poison_cache(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(server, "get_version", lambda: "1.4.0")
    calls: List[str] = []
    _install_fake_httpx(
        monkeypatch,
        {
            GITHUB_PAGES_LATEST_URL: RuntimeError("dns timeout"),
            GITHUB_RELEASES_URL: RuntimeError("reset by peer"),
            GITHUB_RELEASES_API_URL: _FakeResponse(
                403,
                headers={"X-RateLimit-Remaining": "0"},
                text='{"message":"API rate limit exceeded"}',
            ),
        },
        calls,
    )

    res = await server._fetch_latest_release(force=False)
    assert res["checked"] is False
    assert res["has_update"] is False
    assert res["error"] == "rate_limited"
    assert server._update_cache["data"] is None


def test_safe_release_url_and_open_endpoint_reject_untrusted_hosts(monkeypatch: pytest.MonkeyPatch) -> None:
    opened: List[str] = []
    monkeypatch.setattr(server.webbrowser, "open", lambda u: opened.append(u) or True)

    assert server._safe_release_url("https://evil.example/phish") == GITHUB_RELEASES_URL
    assert server._safe_release_url("javascript:alert(1)") == GITHUB_RELEASES_URL
    assert (
        server._safe_release_url("https://zzhqqa478850-lang.github.io/hearparse/#download")
        == "https://zzhqqa478850-lang.github.io/hearparse/#download"
    )

    client = TestClient(server.app)
    r = client.post("/api/update/open", json={"url": "https://evil.example/steal"})
    assert r.status_code == 200
    assert r.json()["url"] == GITHUB_RELEASES_URL
    assert opened == [GITHUB_RELEASES_URL]
