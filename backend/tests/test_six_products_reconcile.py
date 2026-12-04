"""Account opening (4 e-KYC buckets), Passbook Printing and IMPS Money Transfer are reconciled from the data we have."""
from pathlib import Path

import pandas as pd

from app.services import reconciliation_engine as eng

DATA = Path(__file__).resolve().parents[1] / "app" / "data" / "rate_master"
BUCKETS = [
    ("ACC OPEN WITH EKYC AND INIT DEP BELOW 100", 50.0, 20.0),
    ("ACC OPEN WITH EKYC AND INIT DEP BTWN 100 AND 499", 300.0, 30.0),
    ("ACC OPEN WITH EKYC AND INIT DEP BTWN 500 AND 999", 700.0, 40.0),
    ("ACC OPEN WITH EKYC AND INIT DEP 1000 OR ABOVE", 1500.0, 50.0),
]


def _rules():
    return pd.read_csv(DATA / "latest_rate_master.csv", low_memory=False)


def _commission(rows):
    return pd.DataFrame(rows, columns=["csp_id", "transaction_type", "report_base", "actual_commission"])


def _account_tx():
    return pd.DataFrame([
        {"csp_id": "1A850001", "transaction_type": "INITIAL DEPOSIT", "amount": amount, "transaction_date": "2026-10-05"}
        for _, amount, _ in BUCKETS
    ])


def test_account_opening_buckets_are_priced_at_the_ekyc_rates_the_bank_pays():
    bank = _commission([("1A850001", label, 1, rate) for label, _, rate in BUCKETS])
    result = eng.reconcile_transactions(_account_tx(), bank, _rules())
    res = result[0] if isinstance(result, tuple) else result
    rows = res[res["transaction_type"].eq("INITIAL DEPOSIT")].set_index("join_type")
    for label, _, rate in BUCKETS:
        assert float(rows.loc[label, "expected_commission"]) == rate
        assert float(rows.loc[label, "actual_commission"]) == rate
        assert int(rows.loc[label, "required_evidence_transactions"]) == 0


def test_kyc_is_not_assumed_when_the_bank_report_also_has_an_ovd_line():
    tx = _account_tx().assign(join_type=[b[0] for b in BUCKETS], kyc_type="")
    ref = {eng.canonical_key(b[0]): b[0] for b in BUCKETS}
    ref[eng.canonical_key("ACC OPEN WITHOUT EKYC AND INIT DEP BELOW 100")] = "ACC OPEN WITHOUT EKYC AND INIT DEP BELOW 100"
    out = eng.infer_ekyc_from_bank_lines(tx.copy(), ref)
    assert out["kyc_type"].eq("").all()


def test_an_explicit_kyc_column_is_never_overwritten():
    tx = _account_tx().assign(join_type=[b[0] for b in BUCKETS], kyc_type=["OVD", "", "", ""])
    ref = {eng.canonical_key(b[0]): b[0] for b in BUCKETS}
    out = eng.infer_ekyc_from_bank_lines(tx.copy(), ref)
    assert out["kyc_type"].tolist() == ["OVD", "EKYC", "EKYC", "EKYC"]


def test_passbook_rates_come_from_the_approved_reference():
    rules = eng._approved_passbook_rules()
    assert sorted(rules["rate"].astype(float)) == [5.0, 6.0]
    assert set(rules["channel"]) == {"RURAL", "URBAN"}


def test_imps_money_transfer_rule_is_confirmed_in_the_permanent_masters():
    for name in ("latest_rate_master.csv", "approved_rule_master_reference.csv"):
        df = pd.read_csv(DATA / name, dtype=str, keep_default_na=False)
        row = df[df["rule_id"].eq("CM024")].iloc[0]
        assert row["rule_status"] == "CONFIRMED"
