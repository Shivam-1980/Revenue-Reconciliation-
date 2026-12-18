"""Cache of the heavy read-only API answers.

Why: the dashboard asks for the same few large answers (summary, CSP table, transaction types, exceptions, the incentive
controls) from every user, and each answer is rebuilt from the reconciliation result on every request. With one worker those
rebuilds queue up, so waits grow with the number of users (see docs/STRESS_TEST_2026-12-03.md).

What it does: the first request for a given answer builds it; every later request for the same answer, while the data is
unchanged, gets the stored bytes. Nothing is calculated differently, so the numbers cannot differ.

Safety:
* It sits INSIDE the sign-in check (it is added before the authentication middleware), so only signed-in users reach it.
* The key includes the user's organisation, the path, the query string and the data version.
* The data version is the size and modification time of every source/result file plus a counter bumped by any non-GET request
  (an upload, a run, a restore or a clear). A change made by another worker process changes the file times, so it is noticed too.
* Only GET answers with status 200 are stored; a Set-Cookie header is never replayed.
* EKO_RESPONSE_CACHE=0 switches it off.
"""
import asyncio
import os
import threading
from collections import OrderedDict
from pathlib import Path

DATA = Path(__file__).resolve().parent / "data"

CACHEABLE = {
    "/api/dashboard/summary",
    "/api/dashboard/successful-transaction-types",
    "/api/reconciliation/csp",
    "/api/reconciliation/csp-type",
    "/api/reconciliation/transaction-type",
    "/api/reconciliation/exceptions",
    "/api/reconciliation/rural-commission",
    "/api/reconciliation/social-security",
    "/api/reconciliation/passbook-printing",
    "/api/upload/dfs-incentive/reconciliation",
    "/api/upload/tab-incentive/reconciliation",
    "/api/upload/matm-incentive/reconciliation",
    "/api/upload/women-csp-incentive/reconciliation",
    "/api/upload/loan-lead-generation/reconciliation",
    "/api/upload/apy-quarterly/reconciliation",
}
MAX_ENTRY_BYTES = 24 * 1024 * 1024
MAX_ENTRIES = 80
_WATCHED_DIRS = ("", "transactions", "commissions", "rate_master", "supplemental", "rural_csp", "csp_geography", "expected_commission_rule", "audit")

_generation = 0
_gen_lock = threading.Lock()


def bump():
    """Any change request invalidates every stored answer."""
    global _generation
    with _gen_lock:
        _generation += 1


def data_version():
    parts = [_generation]
    for sub in _WATCHED_DIRS:
        folder = DATA / sub if sub else DATA
        try:
            with os.scandir(folder) as it:
                for e in it:
                    if e.is_file(follow_symlinks=False):
                        st = e.stat()
                        parts.append((sub, e.name, st.st_size, st.st_mtime_ns))
        except OSError:
            continue
    parts.sort(key=lambda p: str(p))
    return hash(tuple(parts))


class ResponseCacheMiddleware:
    def __init__(self, app):
        self.app = app
        self._store = OrderedDict()
        self._version = None
        self._locks = {}
        self.enabled = os.getenv("EKO_RESPONSE_CACHE", "1").strip().lower() not in {"0", "false", "no", "off"}

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or not self.enabled:
            return await self.app(scope, receive, send)
        method = scope["method"]
        if method in ("POST", "PUT", "PATCH", "DELETE"):
            await self._pass_and_bump(scope, receive, send)
            return
        path = scope["path"]
        if method != "GET" or path not in CACHEABLE:
            return await self.app(scope, receive, send)

        state = scope.get("state") or {}
        principal = state.get("principal") if isinstance(state, dict) else None
        org = principal.get("org") if isinstance(principal, dict) else None
        version = data_version()
        if version != self._version:
            self._store.clear()
            self._locks.clear()
            self._version = version
        key = (org, path, scope.get("query_string", b""))
        hit = self._store.get(key)
        if hit is None:
            lock = self._locks.setdefault(key, asyncio.Lock())
            async with lock:                      # one request builds the answer, the others wait for it
                hit = self._store.get(key)
                if hit is None:
                    hit = await self._build(scope, receive, send, key, version)
                    return
        self._store.move_to_end(key)
        await self._replay(send, hit)

    async def _pass_and_bump(self, scope, receive, send):
        try:
            await self.app(scope, receive, send)
        finally:
            bump()

    async def _build(self, scope, receive, send, key, version):
        start, chunks = {}, []

        async def capture(message):
            if message["type"] == "http.response.start":
                start.update(message)
            elif message["type"] == "http.response.body":
                chunks.append(message.get("body", b""))
            await send(message)

        await self.app(scope, receive, capture)
        body = b"".join(chunks)
        if start.get("status") == 200 and len(body) <= MAX_ENTRY_BYTES and version == data_version():
            headers = [(k, v) for k, v in start.get("headers", []) if k.lower() not in (b"set-cookie", b"x-cache")]
            self._store[key] = {"status": 200, "headers": headers, "body": body}
            while len(self._store) > MAX_ENTRIES:
                self._store.popitem(last=False)
        return None

    @staticmethod
    async def _replay(send, hit):
        headers = list(hit["headers"]) + [(b"x-cache", b"hit")]
        await send({"type": "http.response.start", "status": hit["status"], "headers": headers})
        await send({"type": "http.response.body", "body": hit["body"]})
