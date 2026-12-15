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
ok_rows["typ"] = ok_rows.transaction_type.map(norm)
sss0 = ok_rows[ok_rows.typ == "CUSTOMER ENROLL FOR SSS"]
print(f"   note: {len(sss0)} CUSTOMER ENROLL FOR SSS rows (Rs {sss0.amt.sum():,.0f}) are replaced by the PMJJBY/PMSBY source by design")
ok_rows = ok_rows[ok_rows.typ != "CUSTOMER ENROLL FOR SSS"].copy()
eng_n = int(num(cs.successful_transactions).sum())
check("1a successful txn count: raw file == engine groups", len(ok_rows) == eng_n, f"raw {len(ok_rows)} engine {eng_n}")
check("1b successful txn amount: raw file == engine groups", abs(ok_rows.amt.sum() - num(cs.transaction_amount).sum()) < 0.5,
      f"raw {ok_rows.amt.sum():.2f} engine {num(cs.transaction_amount).sum():.2f}")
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
# ---- 8. THE PRODUCTS THAT USED TO WAIT FOR EVIDENCE, re-derived independently
from app.services.product_coverage import build_bc_product_coverage
rate_of = lambda a: 20.0 if a < 100 else 30.0 if a < 500 else 40.0 if a < 1000 else 50.0
init = ok_rows[ok_rows.typ == "INITIAL DEPOSIT"].copy()
if len(init):
    init["bucket"] = init.amt.map(lambda a: resolve_transaction_type("INITIAL DEPOSIT", a))
    init["e"] = init.amt.map(rate_of)
    want = init.groupby(["csp", "bucket"]).e.sum()
    got = mapped[mapped.transaction_type.eq("INITIAL DEPOSIT")].set_index(["csp_id", "join_type"]).expected_commission
    got = got[~got.index.duplicated()]
    both = want.index.intersection(got.index)
    bad = [(k, want[k], got[k]) for k in both if pd.isna(got[k]) or abs(want[k] - got[k]) > 0.005]
    check("8a account opening == count x e-KYC rate (20/30/40/50) per CSP+bucket", len(both) == len(want) and not bad,
          f"{len(want)} groups, {len(both)} in engine, {len(bad)} differ" + (f"; e.g. {bad[:2]}" if bad else ""))
imps = ok_rows[ok_rows.typ == "IMPS MONEY TRANSFER"].copy()
if len(imps):
    def _imps(a):
        fee = min(max(a * 0.7 / 100, 10), 35)
        v = min(max(fee * 80 / 100, 8), 28)
        return np.sign(v) * np.floor(np.round(abs(v) * 100, 6) + 0.5) / 100
    imps["e"] = imps.amt.map(_imps)
    want = imps.groupby("csp").e.sum()
    got = mapped[mapped.transaction_type.eq("IMPS MONEY TRANSFER")].set_index("csp_id").expected_commission
    got = got[~got.index.duplicated()]
    bad = [(k, round(want[k], 2), got.get(k)) for k in want.index if pd.isna(got.get(k)) or abs(want[k] - got[k]) > 0.005]
    check("8b IMPS Money Transfer == IMPS Cash schedule per CSP", not bad, f"{len(want)} CSPs, {len(bad)} differ" + (f"; e.g. {bad[:2]}" if bad else ""))
pb = c[c.transaction_type.eq("PASSBOOK PRINTING") & num(c.verified_expected_commission).notna()]
if len(pb):
    unit = num(pb.verified_expected_commission) / num(pb.successful_transactions)
    same = (num(pb.successful_transactions) == num(pb.report_base))
    check("8c passbook compared only where bank count == source count, at Rs 5 or Rs 6 per print",
          same.all() and (((unit - 5).abs() < 1e-6) | ((unit - 6).abs() < 1e-6)).all(), f"{len(pb)} CSPs")
    paid = num(pb.actual_commission) / num(pb.report_base)
    check("8d the bank paid exactly Rs 5 or Rs 6 per print on those CSPs", (((paid - 5).abs() < 1e-6) | ((paid - 6).abs() < 1e-6)).all())
cov = build_bc_product_coverage(bc.assign(transaction_type=bc.transaction_type), c)
raw_types = set(bc.transaction_type.astype(str).str.strip().str.upper().unique())
check("8e every product in the bank report is listed on the dashboard", {p["product"] for p in cov["products"]} == raw_types,
      f"{len(raw_types)} in bank report, {cov['total']} listed")
check("8f bank commission is conserved across the product list", abs(sum(p["bc_commission"] or 0 for p in cov["products"]) - bc.amt.sum()) < 0.5,
      f"{sum(p['bc_commission'] or 0 for p in cov['products']):.2f} vs {bc.amt.sum():.2f}")
check("8g every product has exactly one status", cov["total"] == cov["with_data"] + cov["monthly_control"] + cov["data_not_available"], f"{cov['with_data']}+{cov['monthly_control']}+{cov['data_not_available']}")
print(f"   {cov['total']} products: {cov['reconciled']} reconciled ({cov['with_data']} from the transaction file, {cov['monthly_control']} from SBI monthly sheets), {cov['data_not_available']} data not available")

print("RESULT:", "ALL PASS" if all(res) else f"{res.count(False)} FAILED of {len(res)}")
