"""Independent re-computation of the reconciliation from the raw cleaned inputs, compared with the engine's cache.
usage: verify_recon.py <backend_dir> ; prints PASS/FAIL per check. Read-only."""
import sys, numpy as np, pandas as pd
B = sys.argv[1]
D = B + "/app/data"
sys.path.insert(0, B)
from app.services.reconciliation_engine import resolve_transaction_type, norm
from app.services.recon_scorecard import compute_scorecard

res = []


def check(name, ok, detail=""):
    ok = bool(ok)
    res.append(ok)
    print(("PASS " if ok else "FAIL ") + name + (" | " + detail if detail else ""))


num = lambda s: pd.to_numeric(s, errors="coerce")
tx = pd.read_csv(D + "/transactions/latest_transactions.csv", low_memory=False)
bc = pd.read_csv(D + "/commissions/latest_commission.csv", low_memory=False)
rm = pd.read_csv(D + "/rate_master/latest_rate_master.csv", low_memory=False)
c = pd.read_csv(D + "/reconciliation_cache.csv", low_memory=False)
supp = c.is_supplemental.astype("boolean").fillna(False).astype(bool)

# ---- 1. SOURCE CONSERVATION
tx["csp"] = tx.csp_id.astype(str).str.strip().str.upper()
tx["amt"] = num(tx.amount)
ok_rows = tx[tx.status.astype(str).str.upper().eq("SUCCESS")].copy()
cs = c[~supp]
eng_n = int(num(cs.successful_transactions).sum())
check("1a successful txn count: raw file == engine groups", len(ok_rows) == eng_n, f"raw {len(ok_rows)} engine {eng_n}")
check("1b successful txn amount: raw file == engine groups", abs(ok_rows.amt.sum() - num(cs.transaction_amount).sum()) < 0.5,
      f"raw {ok_rows.amt.sum():.2f} engine {num(cs.transaction_amount).sum():.2f}")
ok_rows["typ"] = ok_rows.transaction_type.map(norm)
per = ok_rows.groupby("csp").size()
eng = cs.groupby("csp_id").successful_transactions.sum()
idx = per.index.union(eng.index)
bad = (per.reindex(idx).fillna(0) - eng.reindex(idx).fillna(0)).abs()
check("1c per-CSP txn count identical for every CSP", (bad == 0).all(), f"{int((bad > 0).sum())} CSPs differ")

# ---- 2. BANK CONSERVATION
bc["amt"] = num(bc.actual_commission)
bc["base"] = num(bc.report_base)
check("2a BC commission total: raw file == engine", abs(bc.amt.sum() - num(c.actual_commission).sum()) < 0.5,
      f"raw {bc.amt.sum():.2f} engine {num(c.actual_commission).sum():.2f}")
n_bc = len(bc.dropna(subset=["amt"]))
check("2b BC row count: raw file == engine commission_report_rows", n_bc == int(num(c.commission_report_rows).sum()),
      f"raw {n_bc} engine {int(num(c.commission_report_rows).sum())}")
check("2c BC report_base total: raw == engine", abs(bc.base.sum() - num(c.report_base).sum()) < 0.5,
      f"raw {bc.base.sum():.1f} engine {num(c.report_base).sum():.1f}")

# ---- 3. JOIN
mapped = c[~supp & c.join_type.notna()]
dup = mapped.duplicated(["csp_id", "join_type"], keep=False)
check("3a no duplicate CSP+type group (unmapped labels have no type key)", not dup.any(), f"{int(dup.sum())} duplicated rows")
for lab, want in [("RD ACCOUNT", "RD OPEN"), ("OPENING OF RD ACCOUNTS", "RD OPEN"), ("RD ACCOUNT OPENING", "RD OPEN"),
                  ("RD OPEN", "RD OPEN"), ("FIXED DEPOSIT", "STDR OPEN"), ("FD OPEN", "STDR OPEN"), ("STDR OPEN", "STDR OPEN"),
                  ("WITHDRAWAL", "CASH WITHDRAWAL"), ("DEPOSIT", "CASH DEPOSIT")]:
    got = resolve_transaction_type(lab)
    check(f"3b alias {lab} -> {want}", got == want, str(got))
unm = ok_rows[ok_rows.typ.map(lambda t: resolve_transaction_type(t, 100.0)).isna()]
eng_unm = int(num(c[c.reconciliation_status.eq("UNMAPPED")].successful_transactions).sum())
print("   unmapped source labels:", unm.typ.value_counts().to_dict())
check("3c unmapped labels are surfaced as UNMAPPED groups (none dropped)", len(unm) == eng_unm, f"{len(unm)} vs engine {eng_unm}")

# ---- 4. COUNT MATCHING
t = c[(c.measurement_type == "TRANSACTION_COUNT") & num(c.report_base).notna() & (num(c.successful_transactions) > 0)]
cv = num(t.successful_transactions) - num(t.report_base)
check("4a count_variance == source - BC base", (num(t.count_variance) - cv).abs().max() < 1e-9)
m = t.count_match_status == "MATCH"
check("4b MATCH only when variance is 0", (cv[m].abs() < 1e-9).all() and (cv[~m].abs() > 1e-9).all())

# ---- 5. FINANCIAL GAP
cp = c[num(c.actual_comparable_commission).notna() & num(c.expected_commission).notna() & c.settlement_rule_approved.astype("boolean").fillna(False).astype(bool)]
gap = num(cp.expected_commission) - num(cp.actual_comparable_commission)
check("5a financial_gap == expected - actual", (num(cp.financial_gap) - gap).abs().max() < 1e-6, f"max diff {(num(cp.financial_gap) - gap).abs().max():.6f}")
st = cp.financial_gap_status
check("5b status follows sign of gap", ((gap.abs() <= 0.005) == st.eq("Matched")).all() and (gap[st.eq("Shortfall")] > 0).all() and (gap[st.eq("Excess")] < 0).all())

# ---- 6. EXPECTED COMMISSION re-derived from the rate master, per transaction
rules = rm[rm.rule_status.eq("CONFIRMED") & rm.rate_type.isin(["FIXED", "PERCENTAGE"])].copy()
for col in ["rate", "fixed_fee", "min_amount", "max_amount", "cap", "floor"]:
    rules[col] = num(rules[col])
rules["transaction_type"] = rules.transaction_type.map(norm)
istrue = lambda v: str(v) == "True"


ok_rows["jt"] = [resolve_transaction_type(t_, a_) for t_, a_ in zip(ok_rows.typ, ok_rows.amt)]
sel = ok_rows[ok_rows.jt.notna() & ~ok_rows.jt.astype(str).str.startswith("ACC OPEN")
              & ~ok_rows.jt.isin(["PASSBOOK PRINTING", "ACCOUNT OPPENING (PMJDY)"])].copy()
amt = sel.amt.to_numpy(float)
for chan in ("RURAL", "URBAN"):
    val = np.full(len(sel), np.nan)
    hits = np.zeros(len(sel), int)
    for _, x in rules.iterrows():
        if not (pd.isna(x.channel) or x.channel == chan):
            continue
        lo = -np.inf if pd.isna(x.min_amount) else x.min_amount
        hi = np.inf if pd.isna(x.max_amount) else x.max_amount
        inlo = amt > lo if istrue(x.min_exclusive) else amt >= lo
        inhi = amt < hi if istrue(x.max_exclusive) else amt <= hi
        m_ = (sel.jt.to_numpy() == x.transaction_type) & inlo & inhi
        if x.rate_type == "FIXED":
            v = np.full(len(sel), x.fixed_fee if (pd.notna(x.fixed_fee) and pd.isna(x.rate)) else x.rate, float)
        else:
            v = amt * x.rate / 100.0
        if pd.notna(x.cap):
            v = np.minimum(v, x.cap)
        if pd.notna(x.floor):
            v = np.maximum(v, x.floor)
        val[m_] = np.round(v[m_] + 1e-9, 2)   # the bank pays per transaction in whole paise
        hits[m_] += 1
    val[hits != 1] = np.nan          # no rule or ambiguous rule: not independently verifiable
    sel["e_" + chan] = val
agg = sel.groupby(["csp", "jt"]).agg(n=("amt", "size"), r=("e_RURAL", lambda x: x.sum(min_count=1) if x.notna().all() else np.nan),
                                       u=("e_URBAN", lambda x: x.sum(min_count=1) if x.notna().all() else np.nan)).reset_index()
engi = mapped.set_index(["csp_id", "join_type"])["expected_commission"]
engi = engi[~engi.index.duplicated()]
tested = agree = 0
miss = []
diffs = []
ev = 0.0
for csp, jt, n_, r_, u_ in agg.itertuples(index=False):
    if (csp, jt) not in engi.index or pd.isna(engi[(csp, jt)]) or (pd.isna(r_) and pd.isna(u_)):
        continue
    e = float(engi[(csp, jt)])
    tested += 1
    ev += e
    if (pd.notna(r_) and abs(r_ - e) < 0.02) or (pd.notna(u_) and abs(u_ - e) < 0.02):
        agree += 1
    else:
        diffs.append(min(abs(r_ - e) if pd.notna(r_) else 1e9, abs(u_ - e) if pd.notna(u_) else 1e9))
        miss.append((csp, jt, e, round(r_, 2) if pd.notna(r_) else None, round(u_, 2) if pd.notna(u_) else None, n_))
print(f"   groups re-derived independently: {tested} (expected Rs {ev:,.2f}); agree {agree}")
print("   largest disagreement Rs", max(diffs) if diffs else 0)
check("6 expected commission == independent rate-master recompute", not miss,
      f"{len(miss)} of {tested} disagree" + (f"; e.g. {miss[:3]}" if miss else ""))

# ---- 7. SCORECARD recomputed from scratch
s = compute_scorecard(c)
cm_ = (~supp) & (num(c.successful_transactions) > 0) & c.settlement_rule_approved.astype("boolean").fillna(False).astype(bool) & num(c.expected_commission).notna() & num(c.actual_comparable_commission).notna()
E = num(c.expected_commission)[cm_]
A = num(c.actual_comparable_commission)[cm_]
sh = (E - A)[(E - A) > 1].sum()
ex = (A - E)[(A - E) > 1].sum()
check("7a shortfall/excess re-derived", abs(s["value"]["shortfall"] - sh) < 0.01 and abs(s["value"]["excess"] - ex) < 0.01,
      f"short {s['value']['shortfall']} vs {sh:.2f}; excess {s['value']['excess']} vs {ex:.2f}")
check("7b accuracy = 100 - gross/expected", abs(s["accuracy_pct"] - round(100 - (sh + ex) / E.sum() * 100, 2)) < 0.011)
check("7c correctly paid <= expected and <= actual",
      s["value"]["correctly_paid"] <= s["value"]["expected_comparable"] + 0.01 and s["value"]["correctly_paid"] <= s["value"]["actual_comparable"] + 0.01)
check("7d percentages within 0..100", all(0 <= s[k] <= 100 for k in ("accuracy_pct", "coverage_pct", "overall_pct")))
g = s["groups"]
check("7e group buckets add up to comparable (within tolerance + shortfall + excess)", g["comparable"] == g["within_tolerance"] + g["shortfall"] + g["excess"], str(g))
print("   scorecard:", s["accuracy_pct"], s["coverage_pct"], s["overall_pct"])
print("RESULT:", "ALL PASS" if all(res) else f"{res.count(False)} FAILED of {len(res)}")
