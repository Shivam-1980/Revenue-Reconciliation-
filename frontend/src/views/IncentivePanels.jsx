import React, { useEffect, useState } from "react";
import { AlertTriangle, RefreshCw } from "lucide-react";
import { CardHeader } from "../components/common.jsx";
import { API_BASE } from "../lib/api.js";
import { fmt, money2 } from "../lib/format.js";

export function DfsReconciliationPanel({historicalData=null,viewingHistory=false}) {
  const [data,setData]=useState(null);
  const [rules,setRules]=useState(null);
  const [loading,setLoading]=useState(true);
  const [rulesLoading,setRulesLoading]=useState(true);
  const [rulesError,setRulesError]=useState("");
  const [error,setError]=useState("");
  const loadRules=async()=>{
    setRulesLoading(true); setRulesError("");
    try {
      const r=await fetch(`${API_BASE}/api/upload/dfs-incentive/rules`);
      const d=await r.json();
      if(!r.ok) throw new Error(d.detail || "Permanent DFS rule matrix could not be loaded.");
      setRules(d.rule_matrix || null);
      if(!d.rule_matrix) throw new Error("DFS rules response did not include rule_matrix.");
    } catch(e) { setRules(null); setRulesError(e.message || "Permanent DFS rules unavailable."); }
    finally { setRulesLoading(false); }
  };
  const load=async()=>{
    setLoading(true); setError("");
    try {
      const r=await fetch(`${API_BASE}/api/upload/dfs-incentive/reconciliation`, {cache:"no-store"});
      const d=await r.json();
      if(!r.ok) throw new Error(d.detail || "DFS reconciliation could not be loaded.");
      setData(d);
    } catch(e) { setData(null); setError(e.message || "DFS reconciliation unavailable."); }
    finally { setLoading(false); }
  };
  useEffect(()=>{if(viewingHistory) setLoading(false); else load(); loadRules();},[viewingHistory]);
  const shownData = viewingHistory ? historicalData : data;
  return <section className="card" style={{marginBottom:18}}>
    <CardHeader title="DFS Priorities Incentive — monthly reconciliation" subtitle={shownData?.available ? `Period: ${(shownData.periods||[]).join(", ")}. CSP-wise expected vs actual incentive from the ${viewingHistory ? "saved period" : "active BC Report"}.` : "Monthly DFS incentive reconciliation and exceptions."} action={!viewingHistory && <button className="rr-btn rr-secondary" onClick={load} disabled={loading}><RefreshCw size={14} className={loading?"spin":""}/> Refresh</button>}/>
    {rulesLoading ? <div className="upload-result"><RefreshCw size={16} className="spin"/><div><strong>Loading permanent DFS rule matrix</strong><span>Reading the saved SBI rule endpoint.</span></div></div>
    : rulesError ? <div className="upload-result error"><AlertTriangle size={16}/><div><strong>Permanent DFS rule matrix unavailable</strong><span>{rulesError}</span></div></div>
    : rules && <div className="table-wrap" style={{marginBottom:14}}><table><thead><tr><th>Permanent DFS Rule</th><th>Slab-1</th><th>Slab-2</th><th>Slab-3</th><th>Slab-4</th><th>Super Slab</th></tr></thead><tbody>
      {(rules.schemes||[]).map(row=><tr key={row.scheme}><td>{row.scheme}</td><td>{row.targets?.["SLAB-1"]}</td><td>{row.targets?.["SLAB-2"]}</td><td>{row.targets?.["SLAB-3"]}</td><td>{row.targets?.["SLAB-4"]}</td><td>{row.targets?.["SUPER SLAB"]}</td></tr>)}
      <tr><td><b>Monthly extra incentive (₹)</b></td>{["SLAB-1","SLAB-2","SLAB-3","SLAB-4","SUPER SLAB"].map(k=><td key={k}><b>{fmt(rules.monthly_extra_incentive_inr?.[k])}</b></td>)}</tr>
      <tr><td><b>Average balance multiplier / comm. (%)</b></td>{["SLAB-1","SLAB-2","SLAB-3","SLAB-4","SUPER SLAB"].map(k=><td key={k}><b>{Number(rules.average_balance_multiplier_percent?.[k]||0).toFixed(2)}%</b></td>)}</tr>
      </tbody></table><div className="muted" style={{padding:"8px 10px",fontSize:12}}>Scheme targets: PMJDY / PMJJBY / PMSBY / APY. Monthly slab incentive is reconciled separately from average-balance commission; average-balance amount needs its approved base/formula. Slab eligibility is not inferred without the current-period CSP scheme counts.</div></div>}
    {loading ? <div className="upload-result"><RefreshCw size={16} className="spin"/><div><strong>Loading DFS reconciliation</strong><span>Reading the active monthly source and BC commission report.</span></div></div>
    : error ? <div className="upload-result error"><AlertTriangle size={16}/><div><strong>DFS reconciliation unavailable</strong><span>{error}</span></div></div>
    : !shownData?.available ? <div className="upload-result error"><AlertTriangle size={16}/><div><strong>DFS reconciliation not ready</strong><span>{shownData?.message || "Upload the matching-period DFS slab sheet and BC Commission Report from Data Upload."}</span></div></div>
    : <>
      <div className="upload-steps">
        <div className="upload-step"><span>1</span><b>Expected: ₹{fmt(shownData.summary?.expected_total)}</b></div>
        <div className="upload-step"><span>2</span><b>Actual: ₹{fmt(shownData.summary?.actual_total)}</b></div>
        <div className="upload-step"><span>3</span><b>Variance: ₹{fmt(shownData.summary?.variance_actual_minus_expected)}</b></div>
        <div className="upload-step"><span>4</span><b>Matched {fmt(shownData.summary?.matched)} / Exceptions {fmt(shownData.summary?.exceptions)}</b></div>
      </div>
      <div className="table-wrap"><table><thead><tr><th>CSP ID</th><th>CSP Name</th><th>Slab</th><th>Expected ₹</th><th>Actual ₹</th><th>Variance ₹</th><th>Status</th></tr></thead>
      <tbody>{(shownData?.rows||[]).map((r,i)=><tr key={`${r.csp_id||"bc"}-${i}`}><td>{r.csp_id||"—"}</td><td>{r.csp_name||"—"}</td><td>{r.slab||"BC only"}</td><td>{r.expected_incentive==null?"N/A":money2(r.expected_incentive)}</td><td>{r.actual_commission==null?"N/A":money2(r.actual_commission)}</td><td>{r.variance_actual_minus_expected==null?"N/A":money2(r.variance_actual_minus_expected)}</td><td>{r.status}</td></tr>)}</tbody></table></div>
    </>}
  </section>;
}

export function WomenCspIncentivePanel({historicalData=null,viewingHistory=false}) {
  const [data,setData]=useState(null); const [loading,setLoading]=useState(true); const [error,setError]=useState("");
  const load=async()=>{setLoading(true);setError("");try{const r=await fetch(`${API_BASE}/api/upload/women-csp-incentive/reconciliation`);const d=await r.json();if(!r.ok)throw new Error(d.detail||"Women CSP reconciliation could not be loaded.");setData(d);}catch(e){setData(null);setError(e.message||"Women CSP reconciliation unavailable.");}finally{setLoading(false);}};
  useEffect(()=>{if(!viewingHistory) load();},[viewingHistory]);
  const shownData=viewingHistory ? historicalData : data;
  const sm=shownData?.summary||{};
  return <section className="card" style={{marginBottom:18}}>
    <CardHeader title="Women CSP Incentive — SBI Rule 24" subtitle={shownData?.available?`Period: ${shownData.period||"saved period"} · Additional 10% on eligible transaction commission, capped at ₹1,000 per CSP/month.`:"Upload current-period Women CSP roster and matching BC report to calculate Rule 24."} action={!viewingHistory && <button className="rr-btn rr-secondary" onClick={load} disabled={loading}><RefreshCw size={14} className={loading?"spin":""}/> Refresh</button>}/>
    {!viewingHistory && loading?<div className="upload-result"><RefreshCw size={16} className="spin"/><div><strong>Loading Women CSP reconciliation</strong><span>Reading the active-period roster and BC report.</span></div></div>
    :!viewingHistory && error?<div className="upload-result error"><AlertTriangle size={16}/><div><strong>Women CSP reconciliation unavailable</strong><span>{error}</span></div></div>
    :!shownData?.available?<div className="upload-result error"><AlertTriangle size={16}/><div><strong>Women CSP reconciliation not ready</strong><span>{shownData?.message||"Upload the current-period Women CSP roster from Data Upload."}</span></div></div>
    :<>
      <div className="rr-mini-grid" style={{marginTop:10}}>
        <div><span>Total bank-paid incentive</span><b>{money2(sm.total_bank_paid)}</b><small>{fmt(sm.bank_paid_csp_count)} CSPs</small></div>
        <div><span>Matched in master</span><b>{money2(sm.matched_in_master_actual)}</b><small>{fmt(sm.matched_in_master_csp_count)} CSPs</small></div>
        <div><span>Bank paid; missing from master</span><b>{money2(sm.bank_paid_extra_actual)}</b><small>{fmt(sm.bank_paid_extra_csp_count)} CSPs</small></div>
        <div><span>Unpaid active shortfall</span><b className={Number(sm.unpaid_shortfall_expected)>0?"warn-text":""}>{money2(sm.unpaid_shortfall_expected)}</b><small>{fmt(sm.unpaid_shortfall_csp_count)} CSPs</small></div>
      </div>
      <div className="table-wrap" style={{marginTop:12}}><table><thead><tr><th>CSP ID</th><th>CSP Name</th><th>Classification</th><th>Base Txn Commission</th><th>Expected Incentive</th><th>Bank Paid</th><th>Variance</th></tr></thead><tbody>{(shownData?.rows||[]).map((r,i)=><tr key={`${r.csp_id}-${i}`}><td>{r.csp_id}</td><td>{r.csp_name||"—"}</td><td>{r.category}</td><td>{money2(r.base_transaction_commission)}</td><td>{money2(r.expected_incentive)}</td><td>{money2(r.actual_incentive)}</td><td className={Number(r.variance_actual_minus_expected)<-0.02?"warn-text":""}>{money2(r.variance_actual_minus_expected)}</td></tr>)}</tbody></table></div>
      {(shownData?.notes||[]).map((n,i)=><p key={i} style={{fontSize:12,color:"var(--muted,#64748b)"}}>{n}</p>)}
    </>}
  </section>;
}

export function PassbookPrintingPanel({data,viewingHistory=false}) {
  if (!data) return null;
  const total=data.total||{};
  return <section className="rr-card" style={{marginTop:16}}>
    <div className="rr-card-head"><div><span className="rr-overline">PASSBOOK PRINTING · {viewingHistory ? "SAVED PERIOD" : "CURRENT PERIOD"}</span><h3>Passbook printing reconciliation</h3><p>{data.source_limit || data.message || "CSP-wise print counts compared with BC-reported counts and commission."}</p></div><span className={`rr-status ${data.available && data.status === "READY" ? "good" : "warn"}`}>{data.status || "NOT AVAILABLE"}</span></div>
    {!data.available ? <div className="rr-alert"><AlertTriangle size={17}/><div><b>Passbook control not available for this period.</b><span>{data.message || "No saved passbook details were available."}</span></div></div> : <>
      <div className="rr-product-summary"><div className="rr-financial-number"><span>Source prints</span><b>{fmt(total.source_prints_including_unresolved ?? total.source_prints)}</b></div><div className="rr-financial-number"><span>BC-reported prints</span><b>{fmt(total.bc_prints)}</b></div><div className="rr-financial-number"><span>Expected (indicative)</span><b>{money2(total.expected_commission_indicative)}</b></div><div className="rr-financial-number penalty"><span>Actual − expected</span><b>{money2(total.commission_difference_actual_minus_expected)}</b></div></div>
      <div className="rr-table-wrap"><table><thead><tr><th>CSP ID</th><th>Period</th><th>Source prints</th><th>BC prints</th><th>Expected (indicative)</th><th>Actual</th><th>Count status</th><th>Cap verification</th></tr></thead><tbody>{(data.rows||[]).map((r,i)=><tr key={`${r.csp_id||"csp"}-${i}`}><td>{r.csp_id||"—"}</td><td>{r.period||"—"}</td><td>{fmt(r.source_count)}</td><td>{fmt(r.bc_count)}</td><td>{r.expected_commission_indicative==null?"N/A":money2(r.expected_commission_indicative)}</td><td>{r.actual_commission==null?"N/A":money2(r.actual_commission)}</td><td>{r.status||"—"}</td><td>{r.cap_status||"NOT_VERIFIABLE_ACCOUNT_LEVEL_SOURCE"}</td></tr>)}</tbody></table></div>
      <p className="rr-muted">Expected amount is indicative because account-level evidence for the five-print monthly cap is not available in the CSP-wise source.</p>
    </>}
  </section>;
}

export function MatmIncentivePanel({historicalData=null,viewingHistory=false}){const [data,setData]=useState(null);const [error,setError]=useState("");const shownData=viewingHistory ? historicalData : data;useEffect(()=>{if(viewingHistory)return;let live=true;fetch(`${API_BASE}/api/upload/matm-incentive/reconciliation`, {cache:"no-store"}).then(async r=>{const d=await r.json();if(!r.ok)throw new Error(d.detail||"m-ATM reconciliation unavailable");return d;}).then(d=>{if(live){setData(d);setError("")}}).catch(e=>{if(live)setError(e.message||"m-ATM reconciliation unavailable")});return()=>{live=false}},[viewingHistory]);if(!shownData?.available)return <section className="rr-card" style={{marginTop:16}}><div className="rr-card-head"><div><span className="rr-overline">M-ATM CASH TRANSACTION INCENTIVE · SBI CM060</span><h3>m-ATM incentive reconciliation</h3><p>₹3 per eligible transaction; maximum ₹1,000 per CSP per month.</p></div><span className="rr-status warn">{shownData?.status||"Source required"}</span></div><div className="rr-alert"><AlertTriangle size={17}/><div><b>Independent CSP-wise m-ATM source is required.</b><span>{shownData?.message||error||"Open Data Upload and upload the current-period CSP_mATM count sheet and matching BC report."}</span></div></div></section>;const s=shownData.summary||{};return <section className="rr-card" style={{marginTop:16}}><div className="rr-card-head"><div><span className="rr-overline">M-ATM CASH TRANSACTION INCENTIVE · {shownData.periods?.join(", ")}</span><h3>m-ATM incentive reconciliation</h3><p>Permanent SBI rule CM060: ₹3 per financial transaction, capped at ₹1,000 per CSP/month.</p></div><span className={`rr-status ${s.short_paid===0&&s.excess_paid===0&&s.source_only===0&&s.bc_only===0?"good":"warn"}`}>{s.match_rate}% exact CSP matches</span></div><div className="rr-product-summary"><div className="rr-financial-number"><span>Expected commission</span><b>{money2(s.expected_total)}</b><small>{fmt(s.source_csp_controls)} source CSPs · {fmt(s.source_transaction_count)} base transactions</small></div><div className="rr-financial-number"><span>Actual bank payment</span><b>{money2(s.actual_total)}</b><small>{fmt(s.bank_recognized_transactions)} bank-recognized transactions</small></div><div className="rr-financial-number penalty"><span>Variance (actual − expected)</span><b>{money2(s.variance_actual_minus_expected)}</b><small>{fmt(s.short_paid)} short · {fmt(s.excess_paid)} excess</small></div></div><div className="rr-alert"><AlertTriangle size={17}/><div><b>Count and commission matches are separate checks.</b><span>{fmt(s.count_matched||0)} exact count matches · {fmt(s.count_mismatches||0)} count mismatches · {fmt(s.count_source_only||0)} source-only count controls · {fmt(s.count_bc_only||0)} BC-only count controls. Source-to-bank count variance: {fmt(s.count_variance_bank_minus_source||0)}.</span></div></div><div className="rr-table-wrap"><table className="rr-table"><thead><tr><th>Period</th><th>CSP Code</th><th>Source Txns</th><th>Bank Txns</th><th>Expected</th><th>Actual</th><th>Variance</th><th>Commission status</th><th>Count status</th><th>Count variance</th></tr></thead><tbody>{(shownData.rows||[]).map((r,i)=><tr key={`${r.period||"BC"}-${r.csp_id}-${i}`}><td>{r.period||"—"}</td><td>{r.csp_id}<small>{r.identity_resolution && r.identity_resolution!=="EXACT_CSP_ID" ? `${r.source_csp_id || ""} · ${r.identity_resolution}` : "Exact CSP ID"}</small></td><td>{fmt(r.matm_transaction_count)}</td><td>{fmt(r.bank_recognized_txns)}</td><td>{money2(r.expected_incentive)}</td><td>{money2(r.actual_commission)}</td><td>{money2(r.variance_actual_minus_expected)}</td><td>{r.status}</td><td>{r.count_status||"N/A"}</td><td>{fmt(r.count_variance_bank_minus_source||0)}</td></tr>)}</tbody></table></div><p className="rr-muted">This is a separate incentive control. Expected uses the uploaded CSP count source; actual uses BC-reported commission. August source values are not preloaded.</p></section>}

export function TabIncentivePanel(){const [data,setData]=useState(null);const [error,setError]=useState("");useEffect(()=>{let live=true;fetch(`${API_BASE}/api/upload/tab-incentive/reconciliation`, {cache:"no-store"}).then(async r=>{const d=await r.json();if(!r.ok)throw new Error(d.detail||"TAB reconciliation unavailable");return d;}).then(d=>{if(live){setData(d);setError("")}}).catch(e=>{if(live)setError(e.message||"TAB reconciliation unavailable")});return()=>{live=false}},[]);if(!data?.available)return <section className="rr-card" style={{marginTop:16}}><div className="rr-card-head"><div><span className="rr-overline">TAB FINANCIAL TRANSACTION INCENTIVE · SBI PERMANENT RULE</span><h3>TAB incentive reconciliation</h3><p>₹5 per eligible transaction; m-ATM excluded; maximum ₹1,000 per CSP per month.</p></div><span className="rr-status warn">{data?.status||"Source required"}</span></div><div className="rr-alert"><AlertTriangle size={17}/><div><b>TAB incentive is separate from the overall KPI until current-period actual payment is verified.</b><span>{data?.message||error||"Open Data Upload and upload the current-period TAB incentive count sheet plus the matching BC commission report."}</span></div></div></section>;const s=data.summary||{};return <section className="rr-card" style={{marginTop:16}}><div className="rr-card-head"><div><span className="rr-overline">TAB FINANCIAL TRANSACTION INCENTIVE · {data.periods?.join(", ")}</span><h3>TAB incentive reconciliation</h3><p>Permanent SBI rule: ₹5 per eligible TAB financial transaction, m-ATM excluded, capped at ₹1,000 per CSP/month.</p></div><span className={`rr-status ${s.short_paid===0&&s.excess_paid===0?"good":"warn"}`}>{s.match_rate}% CSP-month matched</span></div><div className="rr-product-summary"><div className="rr-financial-number"><span>Expected incentive</span><b>{money2(s.expected_total)}</b><small>{fmt(s.control_groups)} CSP-month controls</small></div><div className="rr-financial-number"><span>Actual bank payment</span><b>{money2(s.actual_total)}</b><small>{fmt(s.matched)} matched</small></div><div className="rr-financial-number penalty"><span>Variance (actual − expected)</span><b>{money2(s.variance_actual_minus_expected)}</b><small>{fmt(s.short_paid)} short · {fmt(s.excess_paid)} excess</small></div></div><div className="rr-table-wrap"><table className="rr-table"><thead><tr><th>Period</th><th>CSP Code</th><th>Eligible TAB Txns</th><th>Expected</th><th>Actual</th><th>Variance</th><th>Status</th></tr></thead><tbody>{(data.rows||[]).map((r,i)=><tr key={`${r.period}-${r.csp_id}-${i}`}><td>{r.period}</td><td>{r.csp_id}</td><td>{fmt(r.tab_financial_transactions)}</td><td>{money2(r.expected_incentive)}</td><td>{money2(r.actual_commission)}</td><td>{money2(r.variance)}</td><td>{r.status}</td></tr>)}</tbody></table></div><p className="rr-muted">TAB KPI is shown separately. It will be added to the combined overall control rate only after overall KPI denominator logic is explicitly extended to avoid double counting.</p></section>}


const APY_SHORT = { "2026-01":"Jan","2026-02":"Feb","2026-03":"Mar","2026-04":"Apr","2026-05":"May","2026-06":"Jun","2026-07":"Jul","2026-08":"Aug","2026-09":"Sep","2026-10":"Oct","2026-11":"Nov","2026-12":"Dec" };
const apyMonth = p => APY_SHORT[p] || String(p).slice(2);
const apySigned = n => `${Number(n||0)<0?"-":""}₹${new Intl.NumberFormat("en-IN",{maximumFractionDigits:2}).format(Math.abs(Number(n||0)))}`;

// APY is paid once a quarter, so this panel appears only when the quarterly enrolment sheet has been uploaded.
export function ApyQuarterlyPanel({historicalData=null,viewingHistory=false}) {
  const [data,setData]=useState(null);
  const [error,setError]=useState("");
  const [showAll,setShowAll]=useState(false);
  const [filter,setFilter]=useState("All");
  useEffect(()=>{
    if(viewingHistory) return;
    let live=true;
    fetch(`${API_BASE}/api/upload/apy-quarterly/reconciliation`,{cache:"no-store"}).then(async r=>{const d=await r.json();if(!r.ok)throw new Error(d.detail||"APY control could not be loaded.");return d;})
      .then(d=>{if(live){setData(d);setError("");}}).catch(e=>{if(live)setError(e.message||"APY control unavailable.");});
    return()=>{live=false;};
  },[viewingHistory]);
  const shown=viewingHistory?historicalData:data;
  if(error) return <section className="card" style={{marginBottom:18}}><CardHeader title="APY (Atal Pension Yojana) — quarterly control" subtitle="Quarterly enrolment sheet against the BC report that pays it."/><div className="upload-result error"><AlertTriangle size={16}/><div><strong>APY control unavailable</strong><span>{error}</span></div></div></section>;
  if(!shown||shown.status==="SOURCE_MISSING") return null;
  if(shown.status==="NOT_DUE") return <section className="card" style={{marginBottom:18}}><CardHeader title="APY (Atal Pension Yojana) — quarterly control" subtitle="APY is paid once a quarter."/><div className="muted" style={{padding:"4px 2px",fontSize:13}}>{shown.message}</div></section>;
  if(!shown.available) return <section className="card" style={{marginBottom:18}}><CardHeader title="APY (Atal Pension Yojana) — quarterly control" subtitle={shown.quarter_label?`Quarter ${shown.quarter_label}; paid in the ${shown.payment_label} BC report.`:"Quarterly enrolment sheet against the BC report that pays it."}/><div className="upload-result error"><AlertTriangle size={16}/><div><strong>{shown.status==="PERIOD_MISMATCH"?"Not compared: wrong BC month":"Not compared yet"}</strong><span>{shown.message}</span></div></div></section>;
  const s=shown.summary||{}, periods=shown.periods||[];
  const rows=(shown.rows||[]).filter(r=>filter==="All"||r.status===filter);
  const visible=showAll?rows:rows.slice(0,100);
  const chips=[["Matched",s.matched],["Short Paid",s.short_paid],["Excess Paid",s.excess_paid],["Not Paid",s.not_paid],["BC ONLY",s.bc_only],["Recovery Only",s.recovery_only]].filter(([,n])=>n>0);
  return <section className="card" style={{marginBottom:18}}>
    <CardHeader title="APY (Atal Pension Yojana) — quarterly control" subtitle={`Enrolments of ${shown.quarter_label} × ₹${shown.rule?.rate_per_enrolment} against the APY rows of the ${shown.payment_label} BC report (APY is paid once a quarter).`}/>
    <div className="rr-kpi-row" style={{display:"grid",gridTemplateColumns:"repeat(auto-fit,minmax(170px,1fr))",gap:10,margin:"6px 0 12px"}}>
      <div><small>Enrolments in sheet</small><strong style={{display:"block",fontSize:20}}>{fmt(s.achieved_total)}</strong><small>{periods.map(p=>`${apyMonth(p)} ${fmt(s.achieved_by_period?.[p]||0)}`).join(" · ")}</small></div>
      <div><small>Enrolments paid by bank</small><strong style={{display:"block",fontSize:20}}>{fmt(s.bc_count_total)}</strong><small>{apySigned(s.count_difference_bc_minus_sheet).replace("₹","")} vs sheet</small></div>
      <div><small>Expected commission</small><strong style={{display:"block",fontSize:20}}>{money2(s.expected_commission_total)}</strong><small>sheet × ₹{shown.rule?.rate_per_enrolment} (SBI band ₹{shown.rule?.rate_per_enrolment}–{shown.rule?.rate_max_per_enrolment}; up to {money2(s.expected_commission_max_total)} at the top rate)</small></div>
      <div><small>To claim from SBI</small><strong style={{display:"block",fontSize:20}}>{money2(s.claim_amount||0)}</strong><small>{fmt(s.claim_enrolments||0)} enrolments on {fmt(s.claim_csp_count||0)} CSPs paid less than the sheet · paid above sheet {money2(s.excess_amount||0)} on {fmt(s.excess_csp_count||0)} CSPs</small></div>
      <div><small>Bank paid (APY)</small><strong style={{display:"block",fontSize:20}}>{money2(s.bc_commission_total)}</strong><small>{apySigned(s.difference_bank_minus_expected)} vs expected</small></div>
      <div><small>APY recovery</small><strong style={{display:"block",fontSize:20}}>{apySigned(s.recovery_total)}</strong><small>{fmt(s.recovery_count_total)} enrolments on {fmt(s.recovery_csp_count||0)} CSPs · net paid {money2(s.net_paid_total)}{s.recovery_rate_off_count?` · ${s.recovery_rate_off_count} CSP rate(s) outside ₹60–75`:""}</small></div>
    </div>
    <div className="upload-result"><AlertTriangle size={16}/><div><strong>Read the differences as questions for SBI</strong><span>{shown.note}</span></div></div>
    <div style={{display:"flex",flexWrap:"wrap",gap:8,margin:"10px 0"}}>
      {["All",...chips.map(([k])=>k)].map(k=><button key={k} type="button" className={`ux-linkbtn${filter===k?" active":""}`} aria-pressed={filter===k} onClick={()=>{setFilter(k);setShowAll(false);}} style={{fontWeight:filter===k?700:400}}>{k}{k!=="All"?` (${chips.find(([n])=>n===k)?.[1]})`:` (${(shown.rows||[]).length})`}</button>)}
    </div>
    <div className="rr-type-table-wrap"><table className="rr-type-table"><thead><tr><th>CSP ID</th><th>CSP name</th>{periods.map(p=><th key={p}>{apyMonth(p)} enrolments</th>)}<th>Sheet total</th><th>Bank count</th><th>Expected ₹</th><th>Bank paid ₹</th><th>Recovery ₹</th><th>Difference ₹</th><th>Status</th></tr></thead>
      <tbody>{visible.map(r=><tr key={r.csp_id}><td>{r.csp_id}</td><td>{r.csp_name||""}</td>{periods.map(p=><td key={p}>{fmt(r[`achieved_${p}`]||0)}</td>)}<td>{fmt(r.apy_achieved)}</td><td>{fmt(r.bc_count)}</td><td>{money2(r.expected_commission)}</td><td>{money2(r.bc_commission)}</td><td>{r.recovery_commission?apySigned(r.recovery_commission):"–"}</td><td>{apySigned(r.difference_bank_minus_expected)}</td><td><span className={`rr-type-status ${r.status==="Matched"?"good":"warn"}`}>{r.status}</span></td></tr>)}</tbody></table></div>
    {rows.length>100&&<button type="button" className="ux-linkbtn" onClick={()=>setShowAll(v=>!v)}>{showAll?"Show the first 100 only":`Show all ${rows.length} rows`}</button>}
  </section>;
}
