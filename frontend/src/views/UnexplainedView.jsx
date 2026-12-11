import React, { useEffect, useMemo, useState } from "react";
import { Download, RefreshCw, ShieldCheck } from "lucide-react";
import { MiniStats, Notice, PageToolbar, Pager, SearchField } from "../components/common.jsx";
import { API_BASE, downloadFile, friendlyApiError } from "../lib/api.js";
import { fmt } from "../lib/format.js";

// Repeat and Unexplained: how many payable transactions the bank did not pay for, per CSP and per CSP x product,
// after leaving out the repeats (not payable). Types the SBI sheet does not list are kept apart. Same numbers as the
// downloadable workbook; the bank gives counts only, so the page never claims to know WHICH transaction is missing.
const TABS = [
  ["csp", "By CSP"],
  ["lines", "Unexplained lines"],
  ["repeats", "Repeat transactions"],
  ["notinbank", "Not in SBI sheet"],
];
const LIMIT = 100;

export function UnexplainedView({ periodKey = null, monthLabel = "", onToast = () => {} }) {
  const [data, setData] = useState(null), [error, setError] = useState("");
  const [tab, setTab] = useState("csp"), [search, setSearch] = useState(""), [offset, setOffset] = useState(0);
  const [reps, setReps] = useState(null), [repsError, setRepsError] = useState(""), [repsBusy, setRepsBusy] = useState(false);
  const [downloading, setDownloading] = useState(false);
  const qs = periodKey ? `period_key=${encodeURIComponent(periodKey)}` : "";

  useEffect(() => {
    let live = true;
    setData(null); setError("");
    fetch(`${API_BASE}/api/reconciliation/unexplained${qs ? `?${qs}` : ""}`)
      .then(async r => { const d = await r.json().catch(() => ({})); if (!r.ok) throw new Error(d.detail || "Run the reconciliation first."); if (live) setData(d); })
      .catch(e => { if (live) setError(friendlyApiError(e, "load the repeat and unexplained report")); });
    return () => { live = false; };
  }, [qs]);

  // Repeat transactions are paged on the server (about 11,000 rows a month).
  useEffect(() => {
    if (tab !== "repeats") return;
    let live = true;
    setRepsBusy(true); setRepsError("");
    const p = new URLSearchParams({ offset: String(offset), limit: String(LIMIT) });
    if (periodKey) p.set("period_key", periodKey);
    if (search.trim()) p.set("search", search.trim());
    fetch(`${API_BASE}/api/reconciliation/unexplained/repeats?${p.toString()}`)
      .then(async r => { const d = await r.json().catch(() => ({})); if (!r.ok) throw new Error(d.detail || "Repeat transactions unavailable."); if (live) setReps(d); })
      .catch(e => { if (live) setRepsError(friendlyApiError(e, "load the repeat transactions")); })
      .finally(() => { if (live) setRepsBusy(false); });
    return () => { live = false; };
  }, [tab, offset, search, periodKey]);

  useEffect(() => setOffset(0), [tab, search]);

  const q = search.trim().toUpperCase();
  const match = r => !q || `${r.csp_id} ${r.transaction_type || ""}`.toUpperCase().includes(q);
  const cspRows = useMemo(() => (data?.csp || []).filter(match), [data, q]);
  const unexplainedRows = useMemo(() => (data?.lines || []).filter(r => r.status !== "NOT_IN_BANK_SHEET" && match(r))
    .sort((a, b) => b.not_received - a.not_received || String(a.csp_id).localeCompare(String(b.csp_id))), [data, q]);
  const notInBankRows = useMemo(() => (data?.lines || []).filter(r => r.status === "NOT_IN_BANK_SHEET" && match(r)), [data, q]);
  const list = tab === "csp" ? cspRows : tab === "lines" ? unexplainedRows : tab === "notinbank" ? notInBankRows : (reps?.rows || []);
  const total = tab === "repeats" ? (reps?.total || 0) : list.length;
  const page = tab === "repeats" ? list : list.slice(offset, offset + LIMIT);
  const s = data?.summary;

  const download = async () => {
    if (downloading) return;
    setDownloading(true);
    onToast("info", "Preparing the Repeat and Unexplained workbook…", 120000);
    try {
      const { name } = await downloadFile(`${API_BASE}/api/reconciliation/unexplained/export${qs ? `?${qs}` : ""}`,
        `repeat_and_unexplained_${periodKey || "current"}.xlsx`);
      onToast("good", `Downloaded ${name}. Check your browser's downloads.`);
    } catch (e) { onToast("warn", friendlyApiError(e, "download the repeat and unexplained workbook"), 15000); }
    finally { setDownloading(false); }
  };

  return <div className="rr-analysis-page">
    <PageToolbar overline="REPEAT AND UNEXPLAINED" title={`Commission not received${monthLabel ? `: ${monthLabel}` : ""}`}
      text="Repeat = the same customer did the same product at the same CSP more than once in a day: only the first is paid. Unexplained = payable transactions the bank did not pay for (it paid fewer, or gave no line at all).">
      <div className="rr-seg">{TABS.map(([k, l]) => <button key={k} className={tab === k ? "on" : ""} onClick={() => setTab(k)}>{l}</button>)}</div>
      <SearchField value={search} onChange={setSearch} onClear={() => setSearch("")} placeholder="CSP code or product"/>
      <button className="rr-btn rr-secondary small" onClick={download} disabled={downloading || !data}>{downloading ? <RefreshCw size={14} className="spin"/> : <Download size={14}/>} Download Excel</button>
    </PageToolbar>
    {error && <Notice tone="warn" title="Report unavailable">{error}</Notice>}
    {s && <MiniStats items={[
      ["Transactions done", fmt(s.transactions)],
      ["Repeat (not payable)", fmt(s.repeats)],
      ["Commission was due on", fmt(s.payable)],
      ["UNEXPLAINED (not received)", fmt(s.unexplained), "warn"],
      ["of which bank paid less", fmt(s.paid_less)],
      ["of which bank paid nothing", fmt(s.paid_nothing)],
      ["Not in SBI sheet (kept apart)", fmt(s.not_in_bank_sheet)],
      ["Bank paid more (elsewhere)", fmt(s.bank_paid_more)],
    ]}/>}
    {tab === "repeats" && repsError && <Notice tone="warn" title="Repeat transactions unavailable">{repsError}</Notice>}
    <div className="rr-analysis-table-wrap">
      {tab === "csp" && <table className="rr-analysis-table"><thead><tr><th>CSP</th><th>Repeat transactions</th><th>Unexplained (bank paid less)</th><th>Bank paid nothing</th><th>Total NOT RECEIVED</th><th>Not in SBI sheet</th></tr></thead>
        <tbody>{page.map(r => <tr key={r.csp_id}><td><b>{r.csp_id}</b></td><td>{fmt(r.repeats)}</td><td>{fmt(r.paid_less)}</td><td>{fmt(r.paid_nothing)}</td><td className={r.unexplained ? "warn-text" : ""}><b>{fmt(r.unexplained)}</b></td><td>{r.not_in_bank_sheet ? fmt(r.not_in_bank_sheet) : "-"}</td></tr>)}</tbody></table>}
      {tab === "lines" && <table className="rr-analysis-table"><thead><tr><th>CSP</th><th>Product</th><th>Bank transaction type</th><th>Transactions done</th><th>Repeat (not payable)</th><th>Commission was due on</th><th>Bank paid on</th><th>NOT RECEIVED</th><th>What happened</th></tr></thead>
        <tbody>{page.map((r, i) => <tr key={`${r.csp_id}-${r.transaction_type}-${r.bank_type}-${i}`}><td><b>{r.csp_id}</b></td><td>{r.transaction_type}</td><td>{r.bank_type}</td><td>{fmt(r.successful)}</td><td>{fmt(r.repeats)}</td><td>{fmt(r.payable)}</td><td>{r.bank_paid == null ? "No line" : fmt(r.bank_paid)}</td><td className="warn-text"><b>{fmt(r.not_received)}</b></td><td><span className="rr-type-status warn">{r.status_label}</span></td></tr>)}</tbody></table>}
      {tab === "repeats" && <table className="rr-analysis-table"><thead><tr><th>CSP</th><th>Product</th><th>Group</th><th>Which one</th><th>Customer account</th><th>Date and time</th><th>Reference number</th><th>Amount (Rs)</th><th>Total that day</th><th>Times that day</th></tr></thead>
        <tbody>{page.map((r, i) => <tr key={`${r.group_no}-${r.transaction_id}-${i}`} className={r.repeat ? "rr-row-repeat" : ""}><td><b>{r.csp_id}</b></td><td>{r.transaction_type}</td><td>{r.group_no}</td><td>{r.role}</td><td>{r.customer_account || "-"}</td><td>{r.transaction_date || "-"}</td><td>{r.transaction_id || "-"}</td><td>{fmt(r.amount)}</td><td>{fmt(r.day_amount)}</td><td>{r.day_count}</td></tr>)}</tbody></table>}
      {tab === "notinbank" && <table className="rr-analysis-table"><thead><tr><th>CSP</th><th>Product</th><th>Transactions done</th><th>Repeat (not payable)</th><th>Commission was due on</th></tr></thead>
        <tbody>{page.map((r, i) => <tr key={`${r.csp_id}-${r.transaction_type}-${i}`}><td><b>{r.csp_id}</b></td><td>{r.transaction_type}</td><td>{fmt(r.successful)}</td><td>{fmt(r.repeats)}</td><td>{fmt(r.payable)}</td></tr>)}</tbody></table>}
      {!error && !data && <div className="rr-analysis-empty">Loading...</div>}
      {tab === "repeats" && repsBusy && !reps && <div className="rr-analysis-empty">Loading repeat transactions...</div>}
      {data && !page.length && !(tab === "repeats" && repsBusy) && <div className="rr-analysis-empty">Nothing matches. Clear the search.</div>}
    </div>
    {total > 0 && <Pager from={offset + 1} to={Math.min(offset + LIMIT, total)} total={fmt(total)} canPrev={offset > 0} canNext={offset + LIMIT < total}
      onPrev={() => setOffset(Math.max(0, offset - LIMIT))} onNext={() => setOffset(offset + LIMIT)}/>}
    {data && <Notice tone="info" icon={ShieldCheck} title="How this is counted">
      {data.rule} Commission was due on = transactions done minus repeats. Unexplained = commission was due on minus what the bank paid on, per CSP and product.
      {s?.not_in_bank_sheet_types?.length ? ` ${s.not_in_bank_sheet_types.join(", ")} have no line in the SBI sheet, so they are shown apart and not counted as unexplained.` : ""} {data.note}
    </Notice>}
  </div>;
}
