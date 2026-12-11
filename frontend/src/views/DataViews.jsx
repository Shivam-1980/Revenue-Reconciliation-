import React, { useEffect, useState } from "react";
import { AlertTriangle, CheckCircle2, CircleDollarSign, FileCheck2, FileText, RefreshCw, Search, ShieldCheck, Table2, Users, X, Zap } from "lucide-react";
import { CardHeader, Insight, Kpi, MiniStats, Notice, PageToolbar, Pager, SearchField, StatusBadge } from "../components/common.jsx";
import { API_BASE } from "../lib/api.js";
import { fmt, money, signedMoney } from "../lib/format.js";

export function SourceDataView({kind,title,subtitle,icon:Icon,periodKey=null,periodLabel=""}) {
  const [data,setData]=useState(null), [search,setSearch]=useState(""), [query,setQuery]=useState(""), [offset,setOffset]=useState(0), [error,setError]=useState(""), [sheetName,setSheetName]=useState("");
  const limit=100;
  const load=async(nextOffset=offset,nextQuery=query,nextSheetName=sheetName)=>{
    try{
      setError("");
      const q=new URLSearchParams({offset:String(nextOffset),limit:String(limit)});
      if(nextQuery) q.set("search",nextQuery);
      if(nextSheetName) q.set("sheet_name",nextSheetName);
      if(periodKey&&kind!=="expected_commission_rule") q.set("period_key",periodKey);
      const r=await fetch(`${API_BASE}/api/source-data/${kind}?${q.toString()}`);
      const d=await r.json();
      if(!r.ok) throw new Error(d.detail||"Source data could not be loaded.");
      setData(d); setOffset(nextOffset);
    }catch(e){setData(null);setError(e.message||"Source data could not be loaded.");}
  };
  useEffect(()=>{setSearch("");setQuery("");load(0,"");},[kind,periodKey]);
  const submit=()=>load(0,search.trim());
  const rows=data?.rows||[], cols=data?.columns||[];
  return <div className="rr-analysis-page">
    <PageToolbar overline={periodKey&&kind!=="expected_commission_rule"?`SOURCE DATA · SAVED MONTH${periodLabel?` · ${periodLabel}`:""}`:"SOURCE DATA"} title={title} text={`${subtitle} Nothing is added up or calculated here: every stored row is shown, page by page, with all its columns.`}/>
    {error&&<Notice tone="warn" title="Source data unavailable">{error}</Notice>}
    {data&&<>
      <div className="rr-source-file"><Icon size={16}/><div><strong>{data.filename||"Uploaded file"}</strong><span>Sheet: {data.sheet_name||"—"} · Period: {data.period_start||"—"} to {data.period_end||"—"}</span></div></div>
      <MiniStats items={[["Rows in file",new Intl.NumberFormat("en-IN").format(data.total_rows||0)],["Rows in this search",new Intl.NumberFormat("en-IN").format(data.filtered_rows||0)],["Columns",cols.length],["Page size",`${limit} rows`]]}/>
      <div className="card">{(data.available_sheets||[]).length>1&&<div className="search-row" style={{marginBottom:12}}><label style={{fontWeight:700}}>Workbook sheet</label><select value={sheetName||data.sheet_name||""} onChange={e=>{setSheetName(e.target.value);setOffset(0);load(0,query,e.target.value)}}>{data.available_sheets.map(n=><option key={n} value={n}>{n}</option>)}</select></div>}<div className="search-row"><div className="search-box"><Search size={16}/><input placeholder="Search any value across all columns..." value={search} onChange={e=>setSearch(e.target.value)} onKeyDown={e=>e.key==='Enter'&&submit()}/>{search&&<button onClick={()=>{setSearch("");load(0,"")}}><X size={14}/></button>}</div><button className="primary-btn" onClick={submit}><Search size={15}/> Search</button><button className="secondary-btn" onClick={()=>load(offset,query)}><RefreshCw size={15}/> Refresh</button></div>
        <div className="source-table-wrap"><table className="source-data-table"><thead><tr><th>#</th>{cols.map(c=><th key={c}>{c}</th>)}</tr></thead><tbody>{rows.map((r,i)=><tr key={`${r.__row_number}-${i}`}><td>{r.__row_number}</td>{cols.map(c=><td key={c}>{r[c]===null||r[c]===undefined||r[c]===""?"—":String(r[c])}</td>)}</tr>)}</tbody></table></div>
        <div className="head-actions source-pager"><span>Showing {data.filtered_rows?offset+1:0}–{Math.min(offset+rows.length,data.filtered_rows||0)} of {data.filtered_rows||0}</span><div><button className="secondary-btn" disabled={offset<=0} onClick={()=>load(Math.max(0,offset-limit),query)}>Previous</button><button className="secondary-btn" disabled={offset+limit>=(data.filtered_rows||0)} onClick={()=>load(offset+limit,query)}>Next</button></div></div>
      </div>
    </>}
  </div>;
}

export function TransactionTraceView({rows,total,offset,search,setSearch,onSearch,onPage}) {
  const money=n=>n==null?"N/A":`₹${new Intl.NumberFormat("en-IN",{maximumFractionDigits:2}).format(Number(n||0))}`;
  const shown=rows.length;
  return <div className="rr-analysis-page">
    <PageToolbar overline="TRANSACTIONS" title="Transaction audit trail" text="Look up any successful transaction from the uploaded file and see the commission it should earn and the rule behind it. The commission actually paid is kept per agent and transaction type, because the bank report has no transaction numbers.">
      <SearchField value={search} onChange={setSearch} onSubmit={onSearch} placeholder="Reference number, agent code or transaction type" onClear={()=>{setSearch("");setTimeout(onSearch,0)}}/>
      <button className="rr-btn rr-primary small" onClick={onSearch}><Search size={14}/> Search</button>
    </PageToolbar>
    <MiniStats items={[["Transactions available",total?new Intl.NumberFormat("en-IN").format(total):"0"],["Showing now",shown?`${offset+1} – ${offset+shown}`:"0"],["Page size","100 rows"],["Commission paid","Per agent and type"]]}/>
    {!total&&<Notice tone="info" icon={ShieldCheck} title="Nothing to show yet">Upload the transaction file and the bank commission report, then run the reconciliation to fill this page.</Notice>}
    <div className="rr-analysis-table-wrap"><table className="rr-analysis-table"><thead><tr><th>Reference</th><th>Agent</th><th>Type</th><th>Date</th><th>Amount</th><th>Should earn</th><th>Confirmed amount</th><th>Rate rule</th><th>Status</th></tr></thead><tbody>{rows.map((r,i)=><tr key={`${r.transaction_id||'row'}-${i}`}><td><b>{r.transaction_id||"—"}</b></td><td>{r.csp_id||"—"}</td><td>{r.transaction_type||"—"}</td><td>{r.transaction_date?String(r.transaction_date).slice(0,10):"—"}</td><td>{money(r.amount)}</td><td>{r.expected_commission==null?"N/A":money(r.expected_commission)}</td><td>{r.verified_expected_commission==null?"N/A":money(r.verified_expected_commission)}</td><td>{r.commission_rule_id||r.rate_status||"—"}</td><td><StatusBadge status={r.condition_status||"—"}/></td></tr>)}</tbody></table>{rows.length===0&&<div className="rr-analysis-empty">No transactions match the current search.</div>}</div>
    {total>0&&<Pager from={offset+1} to={Math.min(offset+shown,total)} total={new Intl.NumberFormat("en-IN").format(total)} canPrev={offset>0} canNext={offset+100<total} onPrev={()=>onPage(Math.max(0,offset-100))} onNext={()=>onPage(offset+100)}/>}
  </div>;
}

export function ProcessingView({periodKey=null}){
  const [data,setData]=useState(null); const [mapping,setMapping]=useState([]); const [audit,setAudit]=useState(null); const [error,setError]=useState("");
  useEffect(()=>{setData(null);setMapping([]);setAudit(null);setError("");(async()=>{try{const pq=periodKey?`?period_key=${encodeURIComponent(periodKey)}`:"";const [a,b,c]=await Promise.all([fetch(`${API_BASE}/api/processing/summary${pq}`),fetch(`${API_BASE}/api/processing/mapping${pq}`),periodKey?Promise.resolve({ok:false,json:async()=>({})}):fetch(`${API_BASE}/api/reconciliation/condition-audit/summary`)]);const da=await a.json();const db=await b.json();const dc=await c.json();if(!a.ok)throw new Error(da.detail||"Upload transaction file first");if(!b.ok)throw new Error(db.detail||"Unable to load mapping");setData(da);setMapping(db);if(c.ok)setAudit(dc)}catch(e){setError(e.message||"Unable to load processing data")}})()},[periodKey]);
  if(error) return <div className="upload-result error"><AlertTriangle size={16}/><div><strong>Processing data unavailable</strong><span>{error}</span></div></div>;
  if(!data) return <div className="card"><div className="card-header"><div><h3>Processing transaction file...</h3><p>Loading deterministic validation and normalization results.</p></div></div></div>;
  return <div className="rr-analysis-page">
    <PageToolbar overline="FILE CHECK" title="How the transaction file was prepared" text="Only successful transactions are kept, the data is checked for mistakes, transaction names are matched to the standard list, and everything is made ready to compare with the bank report. No commission rate is guessed here."/>
    <section className="kpi-grid">
      <Kpi icon={FileCheck2} label="Uploaded Rows" value={fmt(data.total_uploaded_rows)} meta={`${fmt(data.successful_rows)} eligible successful`} positive/>
      <Kpi icon={CheckCircle2} label="Success Rate" value={`${Number(data.success_rate||0).toFixed(2)}%`} meta={`${fmt(data.non_successful_rows)} non-success rows`} positive/>
      <Kpi icon={CircleDollarSign} label="Transaction Amount" value={money(data.transaction_amount)} meta="Successful transaction population"/>
      <Kpi icon={Users} label="Unique CSPs" value={fmt(data.unique_csps)} meta={`${fmt(data.unique_transaction_types)} transaction types`}/>
      <Kpi icon={AlertTriangle} label="Duplicate References" value={fmt(data.duplicate_reference_rows)} meta={`${fmt(data.invalid_amount_rows)} invalid amounts`} warning={Number(data.duplicate_reference_rows)>0||Number(data.invalid_amount_rows)>0}/>
      <Kpi icon={Table2} label="Type Mapping" value={`${Number(data.mapped_transaction_type_rate||0).toFixed(2)}%`} meta={`${fmt(data.unmapped_transaction_type_rows)} rows unmapped`} warning={Number(data.unmapped_transaction_type_rows)>0}/>
    </section>
    {audit&&<section className="card"><CardHeader title="SBI transaction condition audit" subtitle="Every successful transaction is classified before expected commission is accepted" action={`${Number(audit.total_transactions||0).toLocaleString("en-IN")} rows checked`}/><div className="insight-list"><Insight icon={CheckCircle2} title="Verified" text={`${fmt(audit.ok)} transactions satisfy one confirmed SBI rule and are included in the verified expected total.`} tone="success"/><Insight icon={AlertTriangle} title="Conditional" text={`${fmt(audit.conditional)} transactions need geography, rule approval or another commercial condition before final calculation.`} tone="warning"/><Insight icon={AlertTriangle} title="Condition fail / Unmapped" text={`${fmt(audit.condition_fail)} condition-fail and ${fmt(audit.unmapped)} unmapped transactions are excluded from the verified expected amount.`} tone="warning"/></div></section>}
    <section className="content-grid"><div className="card"><CardHeader title="Transaction-type mapping" subtitle="Operational transaction type → commission/reporting type"/><div className="table-wrap"><table><thead><tr><th>Transaction Type</th><th>Successful Txns</th><th>Commission Type</th><th>Status</th></tr></thead><tbody>{mapping.map((r,i)=><tr key={`${r.transaction_type_normalized}-${i}`}><td>{r.transaction_type_normalized}</td><td>{fmt(r.successful_transactions)}</td><td>{r.commission_type||"—"}</td><td><StatusBadge status={r.mapping_status}/></td></tr>)}</tbody></table></div></div>
    <div className="card"><CardHeader title="Processing controls" subtitle="Checks performed before reconciliation"/><div className="insight-list">
      <Insight icon={CheckCircle2} title="Successful filter" text={`${fmt(data.successful_rows)} rows qualify from ${fmt(data.total_uploaded_rows)} uploaded rows.`} tone="success"/>
      <Insight icon={CheckCircle2} title="Duplicate check" text={`${fmt(data.duplicate_reference_rows)} duplicate-reference rows detected in the successful population.`} tone="success"/>
      <Insight icon={AlertTriangle} title="Unmapped types" text={`${fmt(data.unmapped_transaction_type_rows)} successful rows are outside the current approved transaction-type mapping and will remain exceptions.`} tone="warning"/>
      <Insight icon={ShieldCheck} title="Expected commission control" text="Only confirmed SBI rules with all required transaction conditions are included in the verified monthly expected total; conditional rows remain excluded until evidence is available." tone="info"/>
    </div></div></section>
  </div>;
}

export function AuditView({auditData,onRefresh,onRun}) {
  if (!auditData) return <div className="upload-page"><div className="card"><CardHeader title="Audit & Reports" subtitle="Loading audit controls and reconciliation history..."/><div className="upload-result info"><RefreshCw size={16} className="spin"/><div><strong>Loading audit data</strong><span>Please wait while the latest reconciliation run and control totals are fetched from the backend.</span></div></div></div></div>;
  if (auditData?.error) return <div className="upload-page"><div className="card"><CardHeader title="Audit & Reports" subtitle="No completed reconciliation run is recorded yet."/><div className="insight info"><AlertTriangle size={17}/><div><strong>Run the reconciliation first</strong><span>Upload the three source files, then click Run Reconciliation. A unique run ID and source hashes will be stored for audit traceability.</span></div></div><button className="primary-btn" onClick={onRun}><Zap size={16}/> Run Reconciliation</button></div></div>;
  const a=auditData?.latest||{}, c=auditData?.controls?.controls||{};
  const checks=[
    ["Successful transactions",c.successful_transaction_count],
    ["Reconciliation groups",c.reconciliation_groups],
    ["Matched groups",c.matched_groups],
    ["Count mismatches",c.count_mismatch_groups],
    ["Shortfall groups",c.shortfall_groups],
    ["Excess groups",c.excess_groups],
    ["Missing commission",c.missing_commission_groups],
    ["Rate master missing",c.rate_master_missing_groups],
    ["Ambiguous rate rules",c.ambiguous_rate_groups],
    ["Unmapped transaction groups",c.unmapped_transaction_groups],
  ];
  return <div className="rr-analysis-page">
    <PageToolbar overline="AUDIT & REPORTS" title="Reconciliation runs and audit trail" text="Every finished run gets its own run number. The exported workbook holds the totals, the exceptions, the rates that were used, a fingerprint of each uploaded file and the earlier runs."/>
    <section className="kpi-grid">{checks.map(([label,value])=><Kpi key={label} icon={label.includes("transaction")?FileCheck2:AlertTriangle} label={label} value={fmt(value)} meta="Current reconciliation run" warning={Number(value||0)>0 && /mismatch|shortfall|excess|missing|ambiguous|unmapped/i.test(label)}/>)}</section>
    <section className="content-grid"><div className="card"><CardHeader title="Latest run" subtitle="Immutable source references for this run"/><div className="table-wrap"><table><tbody><tr><th>Run ID</th><td>{a.run_id}</td></tr><tr><th>Run time (UTC)</th><td>{a.run_at_utc}</td></tr><tr><th>Status</th><td><StatusBadge status={a.status}/></td></tr><tr><th>Transaction file</th><td>{a.transaction_file}</td></tr><tr><th>Commission file</th><td>{a.commission_file}</td></tr><tr><th>Rate master</th><td>{a.rate_master_file}</td></tr><tr><th>Period</th><td>{a.transaction_period_start} → {a.transaction_period_end}</td></tr><tr><th>Calculated expected commission</th><td>{a.expected_commission_calculated==null?"N/A":money(a.expected_commission_calculated)}</td></tr><tr><th>Settlement-comparable expected</th><td>{a.comparable_expected_commission==null?"N/A":money(a.comparable_expected_commission)}</td></tr><tr><th>Comparable actual commission</th><td>{a.actual_comparable_commission==null?"N/A":money(a.actual_comparable_commission)}</td></tr><tr><th>Comparable gap</th><td>{a.comparable_variance==null?"N/A":signedMoney(a.comparable_variance)}</td></tr><tr><th>Final settlement variance</th><td>{a.variance==null?"N/A — source controls unresolved":signedMoney(a.variance)}</td></tr></tbody></table></div></div>
    <div className="card"><CardHeader title="Integrity & control notes" subtitle="What the audit layer guarantees"/><div className="insight-list"><Insight icon={ShieldCheck} title="Source fingerprinting" text="Transaction, commission and rate-master files are fingerprinted with SHA-256 so an exported report can be tied back to the exact source bytes used." tone="success"/><Insight icon={CheckCircle2} title="Deterministic calculation" text="Expected commission comes only from the approved rate/slab master. The system does not infer rates from actual commission." tone="success"/><Insight icon={AlertTriangle} title="Exception transparency" text="Unmapped types, missing rules, ambiguous rules, count mismatches and monetary differences remain visible instead of being silently treated as zero." tone="warning"/><Insight icon={FileText} title="Audit workbook" text="Use Export Report to generate Control Summary, CSP-wise, Transaction Type, CSP + Type, Exceptions, Rate Master Used, Audit Run Log and Source Integrity sheets." tone="info"/></div><div className="head-actions" style={{marginTop:16}}><button className="secondary-btn" onClick={onRefresh}><RefreshCw size={15}/> Refresh Controls</button><button className="primary-btn" onClick={onRun}><Zap size={15}/> Run New Reconciliation</button></div></div></section>
    <section className="card"><CardHeader title="Reconciliation run history" subtitle="Prior runs remain available for audit comparison and source fingerprinting"/><div className="table-wrap"><table><thead><tr><th>Run ID</th><th>Run Time</th><th>Status</th><th>Period</th><th>Calculated Expected</th><th>Comparable Actual</th><th>Final Variance</th></tr></thead><tbody>{(auditData?.history||[]).map((x,i)=><tr key={x.run_id||i}><td>{x.run_id}</td><td>{String(x.run_at_utc||'').replace('T',' ').slice(0,19)}</td><td><StatusBadge status={x.status}/></td><td>{x.transaction_period_start} → {x.transaction_period_end}</td><td>{money(x.expected_commission_calculated ?? x.expected_commission)}</td><td>{money(x.actual_comparable_commission ?? x.actual_commission)}</td><td>{x.variance==null?"N/A":signedMoney(x.variance)}</td></tr>)}</tbody></table></div></section>
  </div>;
}

export function PeriodAnalysisView({grain,setGrain,data,error,start,setStart,end,setEnd,csp,setCsp,type,setType}) {
  const sum=k=>data.reduce((t,r)=>t+(Number(r[k])||0),0);
  const unit=grain==="day"?"days":"months";
  return <div className="rr-analysis-page">
    <PageToolbar overline="PERIOD VIEW" title={`${grain==="day"?"Daily":"Monthly"} reconciliation`} text="Every date or month found in the uploaded transaction file. The commission actually paid is shown day by day only when the bank report carries a date; the app never splits it by guesswork.">
      <div className="rr-seg"><button className={grain==="day"?"on":""} onClick={()=>setGrain("day")}>Daily</button><button className={grain==="month"?"on":""} onClick={()=>setGrain("month")}>Monthly</button></div>
    </PageToolbar>
    <div className="rr-card rr-filters"><div className="rr-field"><label>From</label><input type="date" value={start} onChange={e=>setStart(e.target.value)}/></div><div className="rr-field"><label>To</label><input type="date" value={end} onChange={e=>setEnd(e.target.value)}/></div><div className="rr-field"><label>Agent code (optional)</label><input value={csp} onChange={e=>setCsp(e.target.value)} placeholder="All agents"/></div><div className="rr-field"><label>Transaction type (optional)</label><input value={type} onChange={e=>setType(e.target.value)} placeholder="All types"/></div><button className="rr-btn rr-secondary small" onClick={()=>{setStart("");setEnd("");setCsp("");setType("")}}>Clear filters</button></div>
    {error&&<Notice tone="warn" title="Period view unavailable">{error}</Notice>}
    <MiniStats items={[[unit==="days"?"Days shown":"Months shown",fmt(data.length)],["Successful transactions",fmt(sum("successful_transactions"))],["Should earn",money(sum("expected_commission"))],["Actually paid",money(sum("actual_commission"))]]}/>
    <div className="rr-analysis-table-wrap"><table className="rr-analysis-table"><thead><tr><th>Period</th><th>Successful transactions</th><th title="Same customer, same CSP, same product, same day after the first one: the bank pays the day once on the combined amount">Repeats</th><th>Payable</th><th>Checked</th><th>Coverage</th><th>Transaction amount</th><th>Should earn</th><th>Actually paid</th><th>Difference</th><th>Status</th></tr></thead><tbody>{data.map((r,i)=><tr key={`${r.period}-${i}`}><td><b>{r.period}</b></td><td>{fmt(r.successful_transactions)}</td><td>{r.repeat_transactions==null?"N/A":fmt(r.repeat_transactions)}</td><td>{r.payable_transactions==null?"N/A":fmt(r.payable_transactions)}</td><td>{fmt(r.eligible_transactions)}</td><td>{Number(r.coverage_pct||0).toFixed(2)}%</td><td>{money(r.transaction_amount)}</td><td>{r.expected_commission==null?"N/A":money(r.expected_commission)}</td><td>{r.actual_commission==null?"N/A":money(r.actual_commission)}</td><td>{r.variance==null?"N/A":signedMoney(r.variance)}</td><td><StatusBadge status={r.reconciliation_status || r.actual_commission_status}/></td></tr>)}</tbody></table>{data.length===0&&<div className="rr-analysis-empty">No {unit} match the selected filters.</div>}</div>
  </div>
}
