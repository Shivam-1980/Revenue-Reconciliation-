"""The cache of heavy read-only answers: faster, never different, never reachable without signing in."""
from starlette.applications import Starlette
from starlette.middleware import Middleware
from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.routing import Route
from starlette.testclient import TestClient

from app import response_cache as rc

PATH = "/api/dashboard/summary"


def build(monkeypatch, tmp_path, org=None, results=None):
    monkeypatch.setattr(rc, "DATA", tmp_path)
    calls = {"n": 0}
    queue = list(results or [])

    async def handler(request: Request):
        calls["n"] += 1
        if queue:
            kind = queue.pop(0)
            if kind == "error":
                return JSONResponse({"detail": "boom"}, status_code=500)
            if kind == "cookie":
                r = JSONResponse({"n": calls["n"]})
                r.set_cookie("session", "abc")
                return r
        return JSONResponse({"n": calls["n"], "q": request.url.query})

    async def write(request: Request):
        return JSONResponse({"ok": True})

    class Principal:                       # stands in for the sign-in check that runs before the cache
        def __init__(self, app):
            self.app = app

        async def __call__(self, scope, receive, send):
            if scope["type"] == "http":
                scope.setdefault("state", {})["principal"] = {"org": request_org["v"]}
            await self.app(scope, receive, send)

    request_org = {"v": org}
    app = Starlette(routes=[Route(PATH, handler), Route("/api/upload/x", write, methods=["POST"])],
                    middleware=[Middleware(Principal), Middleware(rc.ResponseCacheMiddleware)])
    return TestClient(app), calls, request_org


def test_second_request_comes_from_memory_and_is_identical(monkeypatch, tmp_path):
    c, calls, _ = build(monkeypatch, tmp_path)
    a, b = c.get(PATH), c.get(PATH)
    assert calls["n"] == 1
    assert a.content == b.content and b.headers["x-cache"] == "hit" and "x-cache" not in a.headers


def test_any_change_request_invalidates(monkeypatch, tmp_path):
    c, calls, _ = build(monkeypatch, tmp_path)
    c.get(PATH)
    c.post("/api/upload/x")
    assert c.get(PATH).json()["n"] == 2


def test_a_changed_data_file_invalidates_even_from_another_process(monkeypatch, tmp_path):
    c, calls, _ = build(monkeypatch, tmp_path)
    c.get(PATH)
    (tmp_path / "reconciliation_cache.csv").write_text("new result")
    assert c.get(PATH).json()["n"] == 2


def test_only_successful_answers_are_stored(monkeypatch, tmp_path):
    c, calls, _ = build(monkeypatch, tmp_path, results=["error"])
    assert c.get(PATH).status_code == 500
    assert c.get(PATH).status_code == 200 and calls["n"] == 2
    c.get(PATH)
    assert calls["n"] == 2


def test_cookies_are_never_replayed(monkeypatch, tmp_path):
    c, calls, _ = build(monkeypatch, tmp_path, results=["cookie"])
    first = c.get(PATH)
    assert "set-cookie" in first.headers
    c.cookies.clear()
    assert "set-cookie" not in c.get(PATH).headers


def test_query_string_and_organisation_are_part_of_the_key(monkeypatch, tmp_path):
    c, calls, org = build(monkeypatch, tmp_path, org="a")
    c.get(PATH + "?x=1")
    c.get(PATH + "?x=2")
    assert calls["n"] == 2
    c.get(PATH + "?x=1")
    assert calls["n"] == 2
    org["v"] = "b"
    c.get(PATH + "?x=1")
    assert calls["n"] == 3


def test_other_paths_are_untouched(monkeypatch, tmp_path):
    c, calls, _ = build(monkeypatch, tmp_path)
    monkeypatch.setattr(rc, "CACHEABLE", set())
    c.get(PATH)
    c.get(PATH)
    assert calls["n"] == 2


def test_it_can_be_switched_off(monkeypatch, tmp_path):
    monkeypatch.setenv("EKO_RESPONSE_CACHE", "0")
    c, calls, _ = build(monkeypatch, tmp_path)
    c.get(PATH)
    c.get(PATH)
    assert calls["n"] == 2


def test_the_cache_sits_behind_the_sign_in_check(monkeypatch):
    """A stored answer is never handed to someone who is not signed in."""
    from app import security_core
    from app.main import app
    monkeypatch.setattr(security_core, "authenticate_request", lambda req: {"sub": "u", "email": "u@example.invalid", "role": "super_admin", "org": None, "via": "test"})
    with TestClient(app, raise_server_exceptions=False) as signed_in:
        signed_in.get(PATH)
        signed_in.get(PATH)
    monkeypatch.setattr(security_core, "authenticate_request", lambda req: None)
    with TestClient(app, raise_server_exceptions=False) as anonymous:
        assert anonymous.get(PATH).status_code == 401
