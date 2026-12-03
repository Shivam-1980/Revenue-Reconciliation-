"""os.replace over a file another request is reading must not fail an upload (Windows sharing violation)."""
import os

import pytest

from app import fs_util


def test_replace_waits_out_a_short_sharing_violation(tmp_path, monkeypatch):
    src, dst = tmp_path / "a.tmp", tmp_path / "a.json"
    src.write_text("new")
    dst.write_text("old")
    real = os.replace
    calls = {"n": 0}

    def flaky(a, b):
        calls["n"] += 1
        if calls["n"] < 4:
            raise PermissionError(5, "Access is denied")
        return real(a, b)

    monkeypatch.setattr(fs_util.os, "replace", flaky)
    monkeypatch.setattr(fs_util.time, "sleep", lambda s: None)
    fs_util.replace_with_retry(src, dst)
    assert dst.read_text() == "new" and calls["n"] == 4


def test_a_permanent_permission_problem_still_surfaces(tmp_path, monkeypatch):
    src, dst = tmp_path / "a.tmp", tmp_path / "a.json"
    src.write_text("new")

    def always(a, b):
        raise PermissionError(5, "Access is denied")

    monkeypatch.setattr(fs_util.os, "replace", always)
    monkeypatch.setattr(fs_util.time, "sleep", lambda s: None)
    with pytest.raises(PermissionError):
        fs_util.replace_with_retry(src, dst, attempts=5)
