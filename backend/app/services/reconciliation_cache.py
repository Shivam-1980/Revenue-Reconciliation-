"""Fast, single-flight cache for deterministic reconciliation results."""
from pathlib import Path
import json
import threading
import pandas as pd

BASE_DIR = Path(__file__).resolve().parents[1]
CACHE_DIR = BASE_DIR / 'data'
CACHE = CACHE_DIR / 'reconciliation_cache.csv'
CACHE_META = CACHE_DIR / 'reconciliation_cache_meta.json'
_LOCK = threading.Lock()


RECONCILIATION_ENGINE_VERSION = '62.6.216-ui-security-speed'

_HASH_MEMO = {}
_HASH_MEMO_LOCK = threading.Lock()
_HASH_MEMO_MAX = 256
_RACY_SECONDS = 2.0


def file_sha256(path):
    """SHA-256 of a file, memoised by (path, size, mtime_ns).

    Files modified within the last couple of seconds are never memoised (same
    "racy timestamp" rule git uses) so a same-size rewrite inside the filesystem
    timestamp granularity can not return a stale digest.
    """
    import hashlib
    import time
    path = Path(path)
    st = path.stat()
    key = (str(path), st.st_size, st.st_mtime_ns)
    with _HASH_MEMO_LOCK:
        hit = _HASH_MEMO.get(key)
    if hit is not None:
        return hit
    digest = hashlib.sha256()
    with path.open('rb') as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b''):
            digest.update(chunk)
    value = digest.hexdigest()
    st2 = path.stat()
    if (st2.st_size, st2.st_mtime_ns) == (st.st_size, st.st_mtime_ns) and (time.time() - st.st_mtime_ns / 1e9) > _RACY_SECONDS:
        with _HASH_MEMO_LOCK:
            if len(_HASH_MEMO) >= _HASH_MEMO_MAX:
                _HASH_MEMO.clear()
            _HASH_MEMO[key] = value
    return value


def signature_from_metadata(meta, tx, cm, rm, geo=None):
    def sig(kind, path):
        item = meta.get(kind) or {}
        # The active file bytes are authoritative. Metadata can lag after manual
        # replacement/recovery, so a stored upload hash must not mask file changes.
        if path is not None and path.exists() and path.is_file():
            return file_sha256(path)
        return item.get('sha256')
    return {'engine_version': RECONCILIATION_ENGINE_VERSION, 'transactions': sig('transactions', tx), 'commission': sig('commission', cm), 'rate_master': sig('rate_master', rm), 'csp_geography': sig('csp_geography', geo) if geo is not None else None}


# One request reads the cached result many times (dashboard, aggregates, history snapshot). The file is parsed once per
# version (size + modification time of the data and meta files) and every caller gets its own copy.
_MEMO_LOCK = threading.Lock()
_memo = {}


def _forget_memo():
    with _MEMO_LOCK:
        _memo.clear()


_IO_LOCK = threading.RLock()


def _replace_with_retry(src, dst, attempts=6):
    import time
    for i in range(attempts):
        try:
            Path(src).replace(dst)
            return
        except PermissionError:
            if i == attempts - 1:
                raise
            time.sleep(0.05 * (i + 1))


def _atomic_write_bytes_or_text(path, writer):
    import uuid
    path = Path(path)
    tmp = path.with_name(f'{path.stem}.{uuid.uuid4().hex}.tmp{path.suffix}')
    try:
        writer(tmp)
        _replace_with_retry(tmp, path)
    finally:
        try:
            tmp.unlink()
        except (FileNotFoundError, PermissionError):
            pass


def read_cached(signature):
    with _IO_LOCK:
        if not CACHE.exists() or not CACHE_META.exists():
            return None
        try:
            m = json.loads(CACHE_META.read_text(encoding='utf-8'))
            if m.get('signature') != signature:
                return None
            data, meta = CACHE.stat(), CACHE_META.stat()
            key = (str(CACHE), data.st_size, data.st_mtime_ns, meta.st_size, meta.st_mtime_ns)
            with _MEMO_LOCK:
                hit = _memo.get('entry')
            if hit is not None and hit[0] == key:
                return hit[1].copy()
            frame = pd.read_csv(CACHE, low_memory=False)
            with _MEMO_LOCK:
                _memo['entry'] = (key, frame.copy())
            return frame
        except Exception:
            return None


def write_cached(result, signature):
    with _IO_LOCK:
        _forget_memo()
        CACHE_DIR.mkdir(parents=True, exist_ok=True)
        # Invalidate meta first so a crash between the two writes can never pair a
        # new signature with an old CSV (or vice versa).
        try:
            CACHE_META.unlink()
        except (FileNotFoundError, PermissionError):
            pass
        _atomic_write_bytes_or_text(CACHE, lambda t: result.to_csv(t, index=False))
        _atomic_write_bytes_or_text(CACHE_META, lambda t: t.write_text(json.dumps({'signature': signature}, indent=2), encoding='utf-8'))


def get_or_compute(signature, compute_fn, force=False, validate_fn=None):
    """Only one request computes a new result; concurrent dashboard calls reuse it.

    force=True skips the cache read and always recomputes. validate_fn (optional)
    is called after compute; if it returns False the inputs changed during the
    computation and the result is returned without being cached.
    """
    if not force:
        cached = read_cached(signature)
        if cached is not None:
            return cached, True
    with _LOCK:
        if not force:
            cached = read_cached(signature)
            if cached is not None:
                return cached, True
        result = compute_fn()
        if validate_fn is not None:
            try:
                still_valid = bool(validate_fn())
            except Exception:
                still_valid = False
            if not still_valid:
                return result, False
        write_cached(result, signature)
        return result, False


AUDIT_FILE_NAMES = ('latest_condition_audit.csv', 'latest_condition_summary.json')


def clear_audit_artifacts():
    for name in AUDIT_FILE_NAMES:
        try:
            (CACHE_DIR / 'audit' / name).unlink()
        except (FileNotFoundError, PermissionError):
            pass


def clear_cache():
    with _IO_LOCK:
        _forget_memo()
        for p in (CACHE, CACHE_META):
            try: p.unlink()
            except FileNotFoundError: pass
        # The row-level condition audit is derived from the same inputs; a stale
        # copy must never be served after the cache is invalidated.
        clear_audit_artifacts()
