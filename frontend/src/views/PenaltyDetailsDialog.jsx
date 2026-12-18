import React, { useEffect, useMemo, useState } from "react";
import { createPortal } from "react-dom";
import { API_BASE, friendlyApiError } from "../lib/api.js";

// The lines behind the dashboard's "Penalty / deduction" card: who was penalised, in which circle, how much, and whether the
// BC workbook's own penalty sheet and circle statement agree. Works for the month in the workspace and for any saved month.
const money = n => `₹${new Intl.NumberFormat("en-IN", { maximumFractionDigits: 2 }).format(Number(n || 0))}`;
const box = { position: "fixed", inset: 0, background: "rgba(15,23,42,.55)", display: "flex", alignItems: "flex-start", justifyContent: "center", zIndex: 2147483000, overflowY: "auto", padding: "4vh 12px" };
const card = { background: "#fff", color: "#0f172a", borderRadius: 12, padding: 20, width: "min(1020px, 96vw)", fontSize: 13.5, lineHeight: 1.45, boxShadow: "0 20px 60px rgba(0,0,0,.35)" };
const th = { textAlign: "left", padding: "8px 10px", fontSize: 12, color: "#475569", background: "#f1f5f9", position: "sticky", top: 0, borderBottom: "1px solid #cbd5e1", whiteSpace: "nowrap" };
const td = { padding: "7px 10px", borderBottom: "1px solid #e2e8f0", verticalAlign: "top" };
const num = { textAlign: "right", fontVariantNumeric: "tabular-nums", whiteSpace: "nowrap" };
const STATUS = {
  MATCHED: ["Matched with penalty sheet", "#166534", "#dcfce7"],
  DEDUCTED: ["Deducted by BC", "#1e3a8a", "#dbeafe"],
  NOT_IN_PENALTY_SHEET: ["Deducted, not in penalty sheet", "#92400e", "#fef3c7"],
  NOT_DEDUCTED_BY_BC: ["In penalty sheet, not deducted", "#991b1b", "#fee2e2"],
  AMOUNT_DIFFERENCE: ["Amount differs from sheet", "#991b1b", "#fee2e2"],
};
const Tile = ({ label, value, sub, tone }) => <div style={{ flex: "1 1 170px", border: "1px solid #e2e8f0", borderRadius: 10, padding: "10px 12px", background: "#f8fafc" }}>
  <div style={{ fontSize: 12, color: "#64748b" }}>{label}</div>
  <div style={{ fontSize: 20, fontWeight: 700, color: tone || "#0f172a" }}>{value}</div>
  {sub ? <div style={{ fontSize: 12, color: "#64748b" }}>{sub}</div> : null}
</div>;
const Check = ({ label, state }) => {
  if (!state) return null;
  const ok = state === "MATCHED";
  return <span style={{ display: "inline-block", marginRight: 8, padding: "3px 9px", borderRadius: 999, fontSize: 12, background: ok ? "#dcfce7" : "#fee2e2", color: ok ? "#166534" : "#991b1b" }}>{label}: {ok ? "matches" : "differs"}</span>;
};

export function PenaltyDetailsDialog({ periodKey = null, monthLabel = "", onClose }) {
  const [data, setData] = useState(null);
  const [error, setError] = useState("");
  const [find, setFind] = useState("");
  const [only, setOnly] = useState(false);
  useEffect(() => {
    let live = true;
    const url = periodKey ? `${API_BASE}/api/reconciliation/history/${encodeURIComponent(periodKey)}/penalty-details` : `${API_BASE}/api/reconciliation/penalty-details`;
    (async () => {
      try {
        const r = await fetch(url, { cache: "no-store" });
        const text = await r.text();
        let d = null; try { d = JSON.parse(text); } catch (_) { throw new Error(text.trim().startsWith("<") ? "Unexpected token '<' is not valid JSON" : "The penalty details could not be read."); }
        if (!r.ok) throw new Error(typeof d?.detail === "string" ? d.detail : "The penalty details could not be loaded.");
        if (live) setData(d);
      } catch (e) { if (live) setError(friendlyApiError(e, "load the penalty details")); }
    })();
    return () => { live = false; };
  }, [periodKey]);
  useEffect(() => {
    const key = e => { if (e.key === "Escape") onClose(); };
    document.addEventListener("keydown", key);
    return () => document.removeEventListener("keydown", key);
  }, [onClose]);

  const rows = useMemo(() => {
    const q = find.trim().toLowerCase();
    return (data?.rows || []).filter(r => (!only || !["MATCHED", "DEDUCTED"].includes(r.status))
      && (!q || [r.csp_id, r.csp_name, r.circle, r.bc_code].some(v => String(v || "").toLowerCase().includes(q))));
  }, [data, find, only]);

  const attention = data?.checks?.csps_needing_attention || 0;
  return createPortal(<div style={box} role="presentation" onMouseDown={e => { if (e.target === e.currentTarget) onClose(); }}>
    <div style={card} role="dialog" aria-modal="true" aria-label="Penalty and deduction details">
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "flex-start", gap: 12 }}>
        <div>
          <h3 style={{ margin: 0, fontSize: 18 }}>Penalty / deduction details{monthLabel ? ` · ${monthLabel}` : ""}</h3>
          <div style={{ color: "#64748b", fontSize: 12.5, marginTop: 2 }}>{data?.source ? `From ${data.source}` : "From the BC report"} · shown as the bank reported it</div>
        </div>
        <button onClick={onClose} aria-label="Close" style={{ border: "1px solid #94a3b8", background: "#fff", borderRadius: 8, padding: "6px 12px", cursor: "pointer", fontSize: 14 }}>Close</button>
      </div>

      {!data && !error && <p role="status">Loading penalty details…</p>}
      {error && <p role="alert" style={{ background: "#fee2e2", padding: 10, borderRadius: 8 }}>{error}</p>}

      {data && <>
        <div style={{ display: "flex", flexWrap: "wrap", gap: 10, margin: "14px 0" }}>
          <Tile label="Total penalty deducted" value={data.total_deducted == null ? "N/A" : `−${money(data.total_deducted)}`} tone="#b45309" sub="Same as the dashboard card" />
          <Tile label="CSPs penalised" value={data.penalised_csps ?? 0} sub={data.by_type?.length ? data.by_type.map(t => t.penalty_type).join(", ") : ""} />
          <Tile label="Penalty sheet (realised)" value={data.penalty_sheet_total == null ? "N/A" : money(data.penalty_sheet_total)} sub="BC sheet: Inactive CSP Penalty" />
          <Tile label="Circle statement" value={data.circle_statement_total == null ? "N/A" : money(data.circle_statement_total)} sub="BC sheet: Circle Wise Break Up" />
        </div>
        <div style={{ marginBottom: 10 }}>
          <Check label="CSP lines vs penalty sheet" state={data.checks?.lines_vs_penalty_sheet} />
          <Check label="CSP lines vs circle statement" state={data.checks?.lines_vs_circle_statement} />
          {attention > 0 && <span style={{ fontSize: 12, color: "#991b1b" }}>{attention} CSP(s) need a look, shown first in the list.</span>}
        </div>

        {data.note && <p style={{ background: "#fef3c7", padding: 10, borderRadius: 8 }}>{data.note}</p>}

        {data.available && <>
          {data.by_circle?.length > 0 && <div style={{ marginBottom: 12 }}>
            <b>By circle</b>
            <div style={{ display: "flex", flexWrap: "wrap", gap: 8, marginTop: 6 }}>
              {data.by_circle.map(c => <span key={c.circle} style={{ border: "1px solid #e2e8f0", borderRadius: 999, padding: "3px 10px", fontSize: 12.5 }}>{c.circle}: <b>{c.csp_count}</b> CSP · {money(c.amount)}</span>)}
            </div>
          </div>}

          <div style={{ display: "flex", flexWrap: "wrap", gap: 10, alignItems: "center", margin: "8px 0" }}>
            <input value={find} onChange={e => setFind(e.target.value)} placeholder="Search CSP ID, name or circle" aria-label="Search penalised CSPs"
              style={{ flex: "1 1 240px", height: 34, padding: "4px 10px", border: "1px solid #94a3b8", borderRadius: 8, fontSize: 13.5 }} />
            {attention > 0 && <label style={{ fontSize: 13 }}><input type="checkbox" checked={only} onChange={e => setOnly(e.target.checked)} /> Only the ones needing a look</label>}
            <span style={{ color: "#64748b", fontSize: 12.5 }}>{rows.length} of {data.rows.length} CSPs</span>
          </div>
          <div style={{ maxHeight: "48vh", overflow: "auto", border: "1px solid #e2e8f0", borderRadius: 8 }}>
            <table style={{ width: "100%", borderCollapse: "collapse", minWidth: 820 }}>
              <thead><tr>
                <th style={th}>#</th><th style={th}>CSP ID</th><th style={th}>CSP name</th><th style={th}>Circle</th><th style={th}>Penalty type</th>
                <th style={{ ...th, ...num }}>Deducted in BC report</th><th style={{ ...th, ...num }}>Penalty sheet (realised)</th><th style={th}>Status</th>
              </tr></thead>
              <tbody>
                {rows.map((r, i) => { const s = STATUS[r.status] || [r.status, "#0f172a", "#f1f5f9"]; return <tr key={r.csp_id}>
                  <td style={td}>{i + 1}</td><td style={td}><b>{r.csp_id}</b></td><td style={td}>{r.csp_name || "—"}</td><td style={td}>{r.circle || "—"}</td>
                  <td style={td}>{(r.penalty_types || []).join(", ") || "—"}</td>
                  <td style={{ ...td, ...num }}>{r.deducted_amount == null ? "—" : `−${money(r.deducted_amount)}`}</td>
                  <td style={{ ...td, ...num }}>{r.penalty_sheet_realised == null ? "—" : money(r.penalty_sheet_realised)}</td>
                  <td style={td}><span style={{ padding: "2px 8px", borderRadius: 999, fontSize: 12, background: s[2], color: s[1], whiteSpace: "nowrap" }}>{s[0]}</span></td>
                </tr>; })}
                {rows.length === 0 && <tr><td style={td} colSpan={8}>No CSP matches.</td></tr>}
              </tbody>
            </table>
          </div>
          <p style={{ color: "#64748b", fontSize: 12.5, margin: "10px 0 0" }}>
            This is what the BC report says was deducted. It does not decide who should have been penalised: the inactivity rule needs facts that are not in these files.
          </p>
        </>}
      </>}
    </div>
  </div>, document.body);
}
