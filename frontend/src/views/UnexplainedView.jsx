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
  ["product", "By product"],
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
  const [prod, setProd] = useState(""), [what, setWhat] = useState("");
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
  useEffect(() => { setProd(""); setWhat(""); }, [periodKey]);

  const q = search.trim().toUpperCase();
  const match = r => !q || `${r.csp_id} ${r.transaction_type || ""}`.toUpperCase().includes(q);
  const cspRows = useMemo(() => (data?.csp || []).filter(match), [data, q]);
  // Same order as the Excel sheet: by CSP, then product.
  const allUnexplained = useMemo(() => (data?.lines || []).filter(r => r.status !== "NOT_IN_BANK_SHEET")
    .sort((a, b) => String(a.csp_id).localeCompare(String(b.csp_id)) || String(a.transaction_type).localeCompare(String(b.transaction_type))), [data]);
  const products = useMemo(() => [...new Set(allUnexplained.map(r => r.transaction_type))].sort(), [allUnexplained]);
  const unexplainedRows = useMemo(() => allUnexplained.filter(r => match(r) && (!prod || r.transaction_type === prod) && (!what || r.status === what)), [allUnexplained, q, prod, what]);
  const notInBankRows = useMemo(() => (data?.lines || []).filter(r => r.status === "NOT_IN_BANK_SHEET" && match(r)), [data, q]);
  const productRows = useMemo(() => (data?.product || []).filter(r => !q || String(r.transaction_type).toUpperCase().includes(q)), [data, q]);
  const productCompared = productRows.filter(r => r.compared), productApart = productRows.filter(r => !r.compared);
  const sumP = k => productCompared.reduce((a, r) => a + (Number(r[k]) || 0), 0);
  const list = tab === "csp" ? cspRows : tab === "product" ? productRows : tab === "lines" ? unexplainedRows : tab === "notinbank" ? notInBankRows : (reps?.rows || []);
  const total = tab === "repeats" ? (reps?.total || 0) : list.length;
  // The CSP / unexplained / not-in-SBI tabs show every row, like the Excel sheet (a scrolling table with a fixed header); only the repeat list is paged.
  const page = list;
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
    <div className="rr-analysis-table-wrap rr-xl-wrap">
      {tab === "csp" && <>
        <div className="rr-xl-title">Repeat and Unexplained count for each CSP</div>
        <table className="rr-xl"><thead><tr><th>CSP ID</th><th>Repeat transactions</th><th>Unexplained (bank paid less)</th><th>Bank paid nothing</th><th>Total NOT RECEIVED (unexplained)</th><th>Not in SBI sheet</th></tr></thead>
        <tbody>{page.map(r => <tr key={r.csp_id}><td className="l">{r.csp_id}</td><td>{fmt(r.repeats)}</td><td>{fmt(r.paid_less)}</td><td>{fmt(r.paid_nothing)}</td><td className={r.unexplained ? "xl-less" : ""}><b>{fmt(r.unexplained)}</b></td><td>{r.not_in_bank_sheet ? fmt(r.not_in_bank_sheet) : "-"}</td></tr>)}</tbody></table></>}
      {tab === "product" && <>
        <div className="rr-xl-title">PRODUCT WISE DIFFERENCE - how many transactions did not get commission, per product</div>
        <div className="rr-xl-sub">NOT RECEIVED = for each CSP, commission due minus what the bank paid, where the bank paid less (or nothing). Bank paid MORE is counted separately and does not reduce NOT RECEIVED.</div>
        <table className="rr-xl"><thead><tr><th>Product</th><th>Transactions done</th><th>Repeat (not payable)</th><th>Commission due on</th><th>Bank paid on</th><th>NOT RECEIVED (bank paid less)</th><th>Bank paid MORE</th><th>Net (due - bank paid)</th><th>CSPs short</th></tr></thead>
        <tbody>{productCompared.map(r => <tr key={r.transaction_type}><td className="l">{r.transaction_type}</td><td>{fmt(r.successful)}</td><td>{fmt(r.repeats)}</td><td>{fmt(r.payable)}</td><td>{fmt(r.bank_paid)}</td><td className={r.not_received ? "xl-less" : ""}><b>{fmt(r.not_received)}</b></td><td>{fmt(r.bank_paid_more)}</td><td>{fmt(r.net)}</td><td>{fmt(r.csps_short)}</td></tr>)}
          {productCompared.length > 0 && <tr className="xl-total"><td className="l"><b>TOTAL</b></td>{["successful", "repeats", "payable", "bank_paid", "not_received", "bank_paid_more", "net", "csps_short"].map(k => <td key={k}><b>{fmt(sumP(k))}</b></td>)}</tr>}
        </tbody></table>
        {productApart.length > 0 && <>
          <div className="rr-xl-sub">Not compared with the bank (the product is not in SBI's commission sheet)</div>
          <table className="rr-xl"><thead><tr><th>Product</th><th>Transactions done</th><th>Repeat (not payable)</th><th>Commission due on</th></tr></thead>
          <tbody>{productApart.map(r => <tr key={r.transaction_type}><td className="l">{r.transaction_type}</td><td>{fmt(r.successful)}</td><td>{fmt(r.repeats)}</td><td>{fmt(r.payable)}</td></tr>)}</tbody></table></>}</>}
      {tab === "lines" && <>
        <div className="rr-xl-title">UNEXPLAINED - how many transactions got no commission, per CSP + product</div>
        <div className="rr-xl-sub">Total not received: {fmt(s?.unexplained || 0)}. <span className="xl-key xl-less">Red</span> = bank paid less. <span className="xl-key xl-nothing">Dark red</span> = bank paid nothing.</div>
        <div className="rr-xl-filters">
          <label>Product <select value={prod} onChange={e => setProd(e.target.value)}><option value="">All products</option>{products.map(p => <option key={p} value={p}>{p}</option>)}</select></label>
          <label>What happened <select value={what} onChange={e => setWhat(e.target.value)}><option value="">All</option><option value="PAID_LESS">Bank paid less</option><option value="PAID_NOTHING">Bank paid nothing</option></select></label>
          <span>{fmt(unexplainedRows.length)} lines · {fmt(unexplainedRows.reduce((a, r) => a + r.not_received, 0))} transactions not received</span>
        </div>
        <table className="rr-xl"><thead><tr><th>CSP ID</th><th>Product</th><th>Transactions done</th><th>Repeat (not payable)</th><th>Commission was due on</th><th>Bank paid on</th><th>NOT RECEIVED</th><th>What happened</th></tr></thead>
        <tbody>{page.map((r, i) => <tr key={`${r.csp_id}-${r.transaction_type}-${r.bank_type}-${i}`}><td className="l">{r.csp_id}</td><td className="l" title={r.bank_type ? `Bank type: ${r.bank_type}` : ""}>{r.transaction_type}</td><td>{fmt(r.successful)}</td><td>{fmt(r.repeats)}</td><td>{fmt(r.payable)}</td><td>{fmt(r.bank_paid == null ? 0 : r.bank_paid)}</td><td className={`xl-nr ${r.status === "PAID_NOTHING" ? "xl-nothing" : "xl-less"}`}><b>{fmt(r.not_received)}</b></td><td className={`l ${r.status === "PAID_NOTHING" ? "xl-nothing" : "xl-less"}`}><b>{r.status_label}</b></td></tr>)}</tbody></table></>}
      {tab === "repeats" && <>
        <div className="rr-xl-title">REPEAT transactions - one by one</div>
        <div className="rr-xl-sub">Orange = REPEAT. In each group the first transaction (commission paid) is on top, its repeats (no commission) below it.</div>
        <table className="rr-xl"><thead><tr><th>CSP ID</th><th>Product</th><th>Group no.</th><th>Which one is this</th><th>Customer account</th><th>Date and time</th><th>Reference Number</th><th>Amount (Rs)</th><th>Total amount that day</th><th>Times done that day</th></tr></thead>
        <tbody>{page.map((r, i) => <tr key={`${r.group_no}-${r.transaction_id}-${i}`} className={r.repeat ? "xl-repeat" : ""}><td className="l">{r.csp_id}</td><td className="l">{r.transaction_type}</td><td>{r.group_no}</td><td className="l">{r.role}</td><td className="l">{r.customer_account || "-"}</td><td className="l">{r.transaction_date || "-"}</td><td className="l">{r.transaction_id || "-"}</td><td>{fmt(r.amount)}</td><td>{r.day_amount == null ? "" : fmt(r.day_amount)}</td><td>{r.day_count}</td></tr>)}</tbody></table></>}
      {tab === "notinbank" && <>
        <div className="rr-xl-title">Products that SBI's commission sheet does not list at all (kept out of Unexplained)</div>
        <div className="rr-xl-sub">Total transactions: {fmt(s?.not_in_bank_sheet || 0)}. Bank report has no line for these products, so we cannot say whether commission was paid.</div>
        <table className="rr-xl"><thead><tr><th>CSP ID</th><th>Product</th><th>Transactions done</th><th>Repeat (not payable)</th><th>Commission was due on</th></tr></thead>
        <tbody>{page.map((r, i) => <tr key={`${r.csp_id}-${r.transaction_type}-${i}`}><td className="l">{r.csp_id}</td><td className="l">{r.transaction_type}</td><td>{fmt(r.successful)}</td><td>{fmt(r.repeats)}</td><td>{fmt(r.payable)}</td></tr>)}</tbody></table></>}
      {!error && !data && <div className="rr-analysis-empty">Loading...</div>}
      {tab === "repeats" && repsBusy && !reps && <div className="rr-analysis-empty">Loading repeat transactions...</div>}
      {data && !page.length && !(tab === "repeats" && repsBusy) && <div className="rr-analysis-empty">Nothing matches. Clear the search.</div>}
    </div>
    {tab === "repeats" && total > 0 && <Pager from={offset + 1} to={Math.min(offset + LIMIT, total)} total={fmt(total)} canPrev={offset > 0} canNext={offset + LIMIT < total}
      onPrev={() => setOffset(Math.max(0, offset - LIMIT))} onNext={() => setOffset(offset + LIMIT)}/>}
    {data && <Notice tone="info" icon={ShieldCheck} title="How this is counted">
      {data.rule} Commission was due on = transactions done minus repeats. Unexplained = commission was due on minus what the bank paid on, per CSP and product.
      {s?.not_in_bank_sheet_types?.length ? ` ${s.not_in_bank_sheet_types.join(", ")} have no line in the SBI sheet, so they are shown apart and not counted as unexplained.` : ""} {data.note}
    </Notice>}
  </div>;
}
