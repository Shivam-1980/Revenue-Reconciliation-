"""Per-installation secrets (signing keys, database password, encryption key) without heavy imports.

Order: environment variable, else ``backend/data/local_secrets.json`` (random value created on first use).
In hosted/production mode a secret must come from the environment.
"""
from __future__ import annotations

import json
import os
import secrets
import subprocess
import threading
import time
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[1]
SECRETS_PATH = Path(os.getenv("EKO_SECRETS_PATH", str(BACKEND_DIR / "data" / "local_secrets.json")))
HOSTED = os.getenv("APP_ENV", "local").strip().lower() in {"production", "hosted"}
_lock = threading.Lock()


class _FileLock:
    """Cross-process lock (exclusive create of a .lock file) so two starting processes never both generate a secrets file."""
    def __init__(self, target: Path, timeout: float = 15.0):
        self.path = target.with_name(target.name + ".lock"); self.timeout = timeout; self.fd = None

    def __enter__(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        deadline = time.monotonic() + self.timeout
        while True:
            try:
                self.fd = os.open(str(self.path), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
                return self
            except FileExistsError:
                try:
                    if time.time() - self.path.stat().st_mtime > 60:      # left behind by a crashed process
                        self.path.unlink(missing_ok=True)
                        continue
                except OSError:
                    pass
                if time.monotonic() > deadline:
                    raise RuntimeError(f"Could not lock {self.path} (another process holds it).")
                time.sleep(0.05)

    def __exit__(self, *exc):
        try:
            if self.fd is not None:
                os.close(self.fd)
        finally:
            try:
                self.path.unlink(missing_ok=True)
            except OSError:
                pass


def get_secret(name: str) -> str:
    value = os.getenv(name, "").strip()
    if value and not value.lower().startswith(("replace", "change", "your-")):
        return value
    if HOSTED:
        # Hosted/production: secrets come from the environment only, never from (or into) a file on disk.
        raise RuntimeError(f"{name} must be set in the environment in hosted/production mode.")
    with _lock:
        if SECRETS_PATH.exists():
            data = _read_secrets()
            if data.get(name):
                return data[name]
        with _FileLock(SECRETS_PATH):
            data = _read_secrets() if SECRETS_PATH.exists() else {}   # another process may have created it meanwhile
            if not data.get(name):
                data[name] = secrets.token_urlsafe(48)
                SECRETS_PATH.parent.mkdir(parents=True, exist_ok=True)
                tmp = SECRETS_PATH.with_name(SECRETS_PATH.name + "." + secrets.token_hex(4) + ".tmp")
                tmp.write_text(json.dumps(data, indent=2), encoding="utf-8")
                os.replace(tmp, SECRETS_PATH)
                restrict_to_current_user(SECRETS_PATH)
            return data[name]


def _read_secrets() -> dict:
    """Read the secrets file. A damaged file is NEVER replaced by fresh random values: that would silently make every
    encrypted backup, saved month and session unreadable. Stop with a clear message instead."""
    try:
        data = json.loads(SECRETS_PATH.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            raise ValueError("not a JSON object")
        return data
    except (OSError, ValueError) as exc:
        raise RuntimeError(f"{SECRETS_PATH} exists but cannot be read ({type(exc).__name__}). Refusing to generate new secrets, because the old "
                           f"ones are needed to open encrypted data. Restore the file from your key copy (backup_database.py export-key) "
                           f"or, only if you are sure nothing encrypted exists, move the damaged file away.") from exc


def restrict_to_current_user(path: Path, recursive: bool = False) -> bool:  # `recursive` kept for callers; children inherit
    """Best effort: only the current user, SYSTEM and Administrators may open ``path`` (folder or file).

    Windows: icacls with inheritance removed. Elsewhere: chmod 700/600. Returns True on success; a failure
    (for example on a drive without permission support) never stops the app.
    """
    path = Path(path)
    try:
        if os.name != "nt":
            path.chmod(0o700 if path.is_dir() else 0o600)
            return True
        who = subprocess.run(["whoami"], capture_output=True, text=True, timeout=15, creationflags=0x08000000).stdout.strip()
        flag = "(OI)(CI)F" if path.is_dir() else "F"
        cmd = ["icacls", str(path), "/inheritance:r", "/grant:r", f"{who}:{flag}", f"*S-1-5-18:{flag}", f"*S-1-5-32-544:{flag}"]
        return subprocess.run(cmd, capture_output=True, timeout=300, creationflags=0x08000000).returncode == 0
    except Exception:
        return False
