"""October files: 'No Slab' = no DFS incentive (expected 0); an EMPTY count = 0; a 'Total' footer in the name column is ignored.
Text that is not a number is still rejected."""
import asyncio
from io import BytesIO

import pytest
from fastapi import HTTPException, UploadFile

from app.api import upload as upload_api
from app.services import upload_metadata as um


def _workspace(monkeypatch, tmp_path):
    data = tmp_path / "data"
    supp = data / "supplemental"
    supp.mkdir(parents=True)
    monkeypatch.setattr(um, "META", data / "upload_metadata.json")
    for attr, value in {
        "SUPPLEMENTAL": supp,
        "DFS_COUNTS": supp / "latest_dfs_incentive_counts.csv", "DFS_META": supp / "latest_dfs_incentive_metadata.json",
        "WOMEN_COUNTS": supp / "latest_women_csp_roster.csv", "WOMEN_META": supp / "latest_women_csp_roster_metadata.json",
        "MATM_COUNTS": supp / "latest_matm_incentive_counts.csv", "MATM_META": supp / "latest_matm_incentive_metadata.json",
    }.items():
        monkeypatch.setattr(upload_api, attr, value)
    monkeypatch.setattr(upload_api, "clear_cache", lambda: None)
    return data


def _up(endpoint, name, text):
    return asyncio.run(endpoint(UploadFile(filename=name, file=BytesIO(text.encode()))))


def test_dfs_no_slab_is_kept_with_zero_expected(monkeypatch, tmp_path):
    _workspace(monkeypatch, tmp_path)
    csv = "S.No,CSP ID,CSP Name,Total Login Days Oct'26,Oct'26 Slab\n1,1A850247,A,29,Slab-3\n2,1A852402,B,29,No Slab\n"
    out = _up(upload_api.dfs_incentive, "DFS_Oct26.csv", csv)
    assert out["saved"] is True and out["validation"]["rows"] == 2
    import pandas as pd
    df = pd.read_csv(upload_api.DFS_COUNTS)
    assert dict(zip(df["slab"], df["expected_incentive"])) == {"SLAB-3": 1800.0, "NO SLAB": 0.0}


def test_dfs_rows_with_blank_slab_are_counted_not_silently_dropped(monkeypatch, tmp_path):
    """A CSP listed with no slab and no login days earned no DFS incentive: it is not reconciled, but the upload reports how many."""
    _workspace(monkeypatch, tmp_path)
    csv = "\n".join(["S.No,CSP ID,CSP Name,Total Login Days Oct'26,Oct'26 Slab", "1,1A850247,A,29,Slab-3", "2,1A850285,B,,", "3,1A850296,C,,"]) + "\n"
    out = _up(upload_api.dfs_incentive, "DFS_Oct26.csv", csv)
    assert out["validation"]["rows"] == 1
    assert out["validation"]["source_rows_blank_slab_ignored"] == 2


def test_dfs_unknown_slab_label_is_still_rejected(monkeypatch, tmp_path):
    _workspace(monkeypatch, tmp_path)
    csv = "S.No,CSP ID,CSP Name,Total Login Days Oct'26,Oct'26 Slab\n1,1A850247,A,29,Slab-9\n"
    with pytest.raises(HTTPException) as e:
        _up(upload_api.dfs_incentive, "DFS_Oct26.csv", csv)
    assert e.value.status_code == 400


def test_matm_blank_count_is_zero_total_footer_ignored_text_rejected(monkeypatch, tmp_path):
    _workspace(monkeypatch, tmp_path)
    csv = "S.No,CSP ID,CSP Name,mATM Transaction Count Oct'26\n1,1A850247,A,4\n2,1A850285,B,\n,,Total,\n"
    out = _up(upload_api.matm_incentive, "mATM_Oct26.csv", csv)
    assert out["saved"] is True and out["validation"]["rows"] == 2
    import pandas as pd
    df = pd.read_csv(upload_api.MATM_COUNTS)
    assert sorted(df["matm_transaction_count"].tolist()) == [0, 4]
    bad = "S.No,CSP ID,CSP Name,mATM Transaction Count Oct'26\n1,1A850247,A,abc\n"
    with pytest.raises(HTTPException) as e:
        _up(upload_api.matm_incentive, "mATM_Oct26.csv", bad)
    assert e.value.status_code == 400


def test_women_blank_count_is_zero_text_rejected(monkeypatch, tmp_path):
    _workspace(monkeypatch, tmp_path)
    csv = "S.No,CSP ID,CSP Name,Gender,Population,Terminal Status,Total Transaction Count Oct'26\n1,1A850473,A,Female,Rural,Active,1184\n2,1A850933,B,Female,,,\n"
    out = _up(upload_api.women_csp_roster, "Women_Oct26.csv", csv)
    assert out["saved"] is True and out["validation"]["rows"] == 2
    bad = csv.replace(",,,\n", ",,,xyz\n")
    with pytest.raises(HTTPException) as e:
        _up(upload_api.women_csp_roster, "Women_Oct26.csv", bad)
    assert e.value.status_code == 400
