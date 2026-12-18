import React, { useEffect, useRef, useState } from "react";
import { AlertTriangle, ArrowUpRight, CheckCircle2, CircleDollarSign, Download, Search, Settings2, ShieldCheck, Filter, TrendingUp, Upload, X, Database, SearchCheck, Gauge, Clock3, WalletCards } from "lucide-react";
import { Cell, PieChart, Pie, ResponsiveContainer, Tooltip } from "recharts";
import { fmt } from "../lib/format.js";
import { PenaltyDetailsDialog } from "./PenaltyDetailsDialog.jsx";
import { ApyQuarterlyPanel, DfsReconciliationPanel, MatmIncentivePanel, PassbookPrintingPanel, WomenCspIncentivePanel } from "./IncentivePanels.jsx";

// Export: the PDF report is the readable summary of the month; the Excel workbook holds every row.
function ExportMenu({ onPdf, onExcel, pdfBusy, exportBusy }) {
  const [open, setOpen] = useState(false), ref = useRef(null);
  useEffect(() => {
    if (!open) return;
    const away = (e) => { if (ref.current && !ref.current.contains(e.target)) setOpen(false); };
    document.addEventListener("mousedown", away);
    return () => document.removeEventListener("mousedown", away);
  }, [open]);
  const pick = (fn) => { setOpen(false); if (fn) fn(); };
  return <div className="rr-export" ref={ref}>
    <button className="rr-btn rr-secondary" aria-haspopup="menu" aria-expanded={open} onClick={() => setOpen(o => !o)} disabled={pdfBusy || exportBusy}><Download size={15}/> {pdfBusy || exportBusy ? "Preparing…" : "Export"}</button>
    {open && <div className="rr-export-menu" role="menu">
      <button role="menuitem" onClick={() => pick(onPdf)}><b>PDF report</b><span>Easy to read: totals, variance and why, missing data</span></button>
      <button role="menuitem" onClick={() => pick(onExcel)}><b>Excel workbook</b><span>Every row, for detailed checking</span></button>
    </div>}
  </div>;
}

export function ReconciliationView({apyCommission,matmCommission,passbookCommission,historicalWomenCspIncentive,viewingHistory,ruralCommission,dfsCommission,tabCommission,loanLeadCommission,summary,uploadSources,dataError,cspData,typeData,sourceTypeData,sourceTypeTotal,exceptions,pieData,search,setSearch,csp,type,status,apiVersion,onShowFilters,onExport,onExportPdf,pdfBusy=false,exportBusy=false,onNavigate,periodKey=null}) {
  const [showPenalty,setShowPenalty]=useState(false);
  const openPenalty=()=>setShowPenalty(true);
  const penaltyKey=e=>{ if(e.key==='Enter'||e.key===' '){ e.preventDefault(); openPenalty(); } };
  const clickable={role:'button',tabIndex:0,onClick:openPenalty,onKeyDown:penaltyKey,style:{cursor:'pointer'},title:'Click to see which CSPs were penalised'};
  const money2 = n => `₹${new Intl.NumberFormat('en-IN',{maximumFractionDigits:2}).format(Number(n||0))}`;
  const money0 = n => `₹${new Intl.NumberFormat('en-IN',{maximumFractionDigits:0}).format(Number(n||0))}`;
  const compact = n => new Intl.NumberFormat('en-IN',{notation:'compact',maximumFractionDigits:1}).format(Number(n||0));
  const signed = n => `${Number(n||0)<0?'-':''}₹${new Intl.NumberFormat('en-IN',{maximumFractionDigits:2}).format(Math.abs(Number(n||0)))}`;
  const period = uploadSources?.transactions?.period_start && uploadSources?.transactions?.period_end
    ? `${uploadSources.transactions.period_start} → ${uploadSources.transactions.period_end}` : 'Current upload';
  const matched = Number(summary?.count_matched_groups || 0);
  const controlGroups = Number(summary?.count_control_groups || 0);
  const exceptionGroups = Math.max(0, controlGroups - matched);
  const successful = Number(summary?.successful_transactions || 0);
  const eligible = Number(summary?.eligible_transactions || 0);
  const approvedTransactions = Number(summary?.fully_comparable_transactions || 0);
  const ruleCoverage = Number(summary?.settlement_rule_coverage ?? summary?.rate_rule_coverage ?? 0);
  const matchRate = Number(summary?.reconciliation_rate || (controlGroups ? matched / controlGroups * 100 : 0));
  // Keep two explicitly different KPIs: the health donut is transaction-only,
  // while the command-center hero uses the combined controlled rate when
  // the backend confirms current-period Rural and/or DFS controls. Never hardcode a rate.
  const ruralRows = Array.isArray(ruralCommission?.rows) ? ruralCommission.rows : [];
  const ruralAvailable = Boolean(ruralCommission?.available) && ruralRows.length > 0;
  const ruralGroups = Number(summary?.rural_commission_control_groups ?? ruralCommission?.summary?.rural_csp_count ?? ruralRows.length ?? 0);
  const ruralMatched = Number(summary?.rural_commission_matched_controls ?? ruralRows.filter(x => String(x.status || '') === 'Matched').length);
  // Derived locally from the current Rural control population; avoids a render-time ReferenceError.
  const ruralMatchRate = ruralGroups > 0 ? (ruralMatched / ruralGroups) * 100 : null;
  const overallRateValue = summary?.overall_controlled_reconciliation_rate;
  // The backend only publishes this KPI when a current-period Rural control is available.
  // Do not gate it on ruralRows being loaded in this separate panel: summary and Rural
  // detail endpoints can resolve at different times, which previously forced the hero
  // back to the transaction-only rate (e.g. 50%) despite a valid combined KPI (61.4%).
  const overallRateAvailable = overallRateValue !== null && overallRateValue !== undefined
    && Number.isFinite(Number(overallRateValue))
    && Number(summary?.overall_controlled_groups || 0) > 0;
  // Headline includes distinct, READY control populations: successful transaction
  // count groups, Rural CSP, DFS, PMJJBY/PMSBY, and Passbook. Women CSP Rule 24 is
  // deliberately kept as a separate monthly incentive KPI to avoid conflating it.
  const allSourceRateValue = summary?.all_source_control_rate;
  const allSourceRateAvailable = allSourceRateValue !== null && allSourceRateValue !== undefined
    && Number.isFinite(Number(allSourceRateValue))
    && Number(summary?.all_source_control_groups || 0) > 0;
  const extendedControlsAvailable = allSourceRateAvailable || overallRateAvailable
    || Number(summary?.dfs_control_groups || 0) > 0
    || Number(summary?.women_csp_control_groups || 0) > 0;
  const heroControlGroups = allSourceRateAvailable ? Number(summary?.all_source_control_groups) : (overallRateAvailable ? Number(summary?.overall_controlled_groups ?? controlGroups + ruralGroups) : controlGroups);
  const heroMatchedGroups = allSourceRateAvailable ? Number(summary?.all_source_control_matched_groups) : (overallRateAvailable ? Number(summary?.overall_controlled_matched_groups ?? matched + ruralMatched) : matched);
  // The displayed numerator/denominator are the canonical source of truth.
  // Do not show a separately cached/backend rate that can drift from those counts.
  const heroRate = heroControlGroups > 0 ? (heroMatchedGroups / heroControlGroups) * 100 : 0;
  const heroExceptionGroups = Math.max(0, heroControlGroups - heroMatchedGroups);
  // Health chart and hero always use the same uploaded-control population.
  const healthMatchedGroups = allSourceRateAvailable ? heroMatchedGroups : (overallRateAvailable ? heroMatchedGroups : matched);
  const healthControlGroups = allSourceRateAvailable ? heroControlGroups : (overallRateAvailable ? heroControlGroups : controlGroups);
  const healthExceptionGroups = Math.max(0, healthControlGroups - healthMatchedGroups);
  const healthRate = healthControlGroups > 0 ? (healthMatchedGroups / healthControlGroups) * 100 : 0;
  // Both KPI widgets must use identical counts and rounding to one decimal.
  const displayedHeroRate = Number(heroRate.toFixed(1));
  // Single formatted percentage source for both widgets. The health donut uses
  // the same canonical matched/total control population as the headline, so it
  // must not independently round a separately-derived rate.
  const displayedHealthRate = displayedHeroRate;
  const ruralExceptions = ruralRows.filter(x => String(x.status || '') !== 'Matched').sort((a,b) => Math.abs(Number(b.difference_bank_minus_expected || 0)) - Math.abs(Number(a.difference_bank_minus_expected || 0)));
  const expected = summary?.expected_commission_comparable ?? summary?.verified_expected_commission ?? summary?.provisional_transaction_expected_commission;
  const verifiedExpected = summary?.verified_expected_commission;
  const actual = summary?.actual_comparable_commission ?? summary?.provisional_actual_transaction_commission;
  const variance = summary?.comparable_variance ?? summary?.provisional_financial_gap;
  const calculatedExpected = summary?.calculated_expected_commission;
  const transactionAmount = Number(summary?.transaction_amount || 0);
  const grossCommission = summary?.bc_reported_gross_commission ?? summary?.bc_report_total_commission;
  const penalty = summary?.penalty_amount;
  const netPayable = summary?.bc_net_payable ?? summary?.final_commission ?? summary?.bc_reported_net_payable;
  const countMismatch = Number(summary?.count_mismatch_groups || 0);
  const missingCommission = Number(summary?.missing_commission_groups || 0);
  const rateMissing = Number(summary?.rate_master_missing_groups || 0);
  const unmapped = Number(summary?.unmapped_groups || summary?.unmapped_transaction_groups || 0);
  const health = matchRate >= 98 && exceptionGroups === 0 ? 'Reconciled' : matchRate >= 90 ? 'Needs attention' : 'Critical';
  const healthTone = health === 'Reconciled' ? 'good' : health === 'Needs attention' ? 'warn' : 'bad';
  const visibleCsps = cspData.filter(r => (csp === 'All CSPs' || r.csp === csp) && (!search || `${r.csp} ${r.name}`.toLowerCase().includes(search.toLowerCase())));
  // A product with no source transactions (e.g. STDR OPEN in Oct) is shown once, in its "Data not available" row below, not as a second BC-only row.
  const noDataNames = new Set((Array.isArray(summary?.bc_product_coverage?.products) ? summary.bc_product_coverage.products : [])
    .filter(p => p.status === 'DATA_NOT_AVAILABLE').map(p => String(p.product||'').trim().toUpperCase()));
  const visibleTypes = typeData.filter(r => !noDataNames.has(String(r.type||'').trim().toUpperCase()) && (type === 'All Transaction Types' || r.type === type) && (!search || r.type.toLowerCase().includes(search.toLowerCase())));
  // Rural Commission is a monthly CSP incentive, not a per-transaction type.
  // Render it as an explicitly labelled control row so the monthly table remains complete
  // without mixing CSP counts into transaction counts or inventing a count variance.
  const showRuralInTypeTable = (type === 'All Transaction Types' || type === 'Rural Commission')
    && (!search || 'rural commission'.includes(search.trim().toLowerCase()));
  const showDfsInTypeTable = (type === 'All Transaction Types' || type === 'DFS PRIORITIES INCENTIVE' || type === 'DFS Incentive')
    && (!search || 'dfs priorities incentive'.includes(search.trim().toLowerCase()) || 'dfs incentive'.includes(search.trim().toLowerCase()));
  const showWomenInTypeTable = (type === 'All Transaction Types' || type === 'WOMEN CSP INCENTIVE' || type === 'Women CSP Incentive')
    && (!search || 'women csp incentive'.includes(search.trim().toLowerCase()) || 'rule 24'.includes(search.trim().toLowerCase()));
  const showLoanLeadInTypeTable = (type === 'All Transaction Types' || type === 'LOAN LEAD GENERATION' || type === 'Loan Lead Generation')
    && (!search || 'loan lead generation activities'.includes(search.trim().toLowerCase()) || 'loan lead generation'.includes(search.trim().toLowerCase()));
  const loanLeadAvailable = Boolean(loanLeadCommission?.available);
  // The bank lists each loan product as its own line; show one row per product when the BC report has them.
  const loanLeadBcProducts = (Array.isArray(summary?.bc_product_coverage?.products) ? summary.bc_product_coverage.products : []).filter(p => /LOAN LEAD GENERATION$/.test(String(p.product||'').toUpperCase()) && p.status === 'MONTHLY_CONTROL');
  const loanLeadSummary = loanLeadCommission?.summary || {};
  // APY is paid once a quarter: the bank's APY / APY RECOVERY lines are compared with the quarter's enrolment sheet (not with transactions).
  const apySummary = summary?.apy_control_summary || null;
  const apyBcProducts = (Array.isArray(summary?.bc_product_coverage?.products) ? summary.bc_product_coverage.products : []).filter(p => /^APY( RECOVERY)?$/.test(String(p.product||'').toUpperCase()) && p.status === 'MONTHLY_CONTROL');
  const showApyInTypeTable = apyBcProducts.length > 0 && (type === 'All Transaction Types' || /^APY/.test(String(type).toUpperCase()))
    && (!search || 'apy atal pension yojana recovery'.includes(search.trim().toLowerCase()));
  const showTabInTypeTable = (type === 'All Transaction Types' || type === 'TAB FINANCIAL TRANSACTION INCENTIVE' || type === 'TAB Incentive')
    && (!search || 'tab financial transaction incentive'.includes(search.trim().toLowerCase()) || 'tab incentive'.includes(search.trim().toLowerCase()));
  // Monthly printer reimbursement is a non-transactional SBI incentive, but it
  // must remain visible in the transaction-type control table as a separate row.
  // Expected stays N/A until independent active/deployed printer evidence exists.
  const showPrinterReimbursementInTypeTable = (type === 'All Transaction Types' || type === 'PASSBOOK PRINTER COST REIMBURSEMENT' || type === 'Passbook Printer Cost Reimbursement')
    && (!search || 'passbook printer cost reimbursement'.includes(search.trim().toLowerCase()) || 'printer reimbursement'.includes(search.trim().toLowerCase()));
  const penaltyInfo = summary?.penalty_assessment || {};
  const showPenaltyInTypeTable = Number(penaltyInfo.rows||0) > 0 && (type === 'All Transaction Types' || type === 'PENALTY FOR CSP INACTIVITY')
    && (!search || 'penalty for csp inactivity'.includes(search.trim().toLowerCase()) || 'penalty'.includes(search.trim().toLowerCase()));
  const printerReimbursementControl = (summary?.monthly_expected_components || []).find(c => String(c.component || '').toLowerCase() === 'passbook printer cost reimbursement') || {};
  const dfsAvailable = Boolean(dfsCommission?.available) && dfsCommission?.status === 'READY';
  const dfsSummary = dfsCommission?.summary || {};
  const tabAvailable = Boolean(tabCommission?.available) && tabCommission?.status === 'READY';
  const tabSummary = tabCommission?.summary || {};
  const matmAvailable = Boolean(matmCommission?.available) && matmCommission?.status === 'READY';
  const matmSummary = matmCommission?.summary || {};
  const showMatmInTypeTable = (type === 'All Transaction Types' || type === 'MATM CASH TRANSACTIONS INCENTIVE' || type === 'm-ATM Cash Incentive' || type === 'm-ATM')
    && (!search || 'matm cash transactions incentive'.includes(search.trim().toLowerCase()) || 'm-atm'.includes(search.trim().toLowerCase()));
  const dfsMatched = Number(dfsSummary.matched || 0);
  const dfsExpected = dfsSummary.expected_total;
  const dfsActual = dfsSummary.actual_total;
  const dfsVariance = dfsSummary.variance_actual_minus_expected;
  const ruralPaidCspCount = ruralRows.filter(x => Number(x.actual_commission || 0) > 0).length
    + Number(ruralCommission?.summary?.unmapped_paid_csp_count || 0);
  const ruralExpectedAmount = ruralCommission?.summary?.expected_commission;
  const ruralActualAmount = ruralCommission?.summary?.total_bank_rural_commission;
  // Products the bank paid on that have no transaction data in the source files: listed, not left out.
  const productCoverage = summary?.bc_product_coverage || {};
  // Reconciled = reconciled from the transaction file or from SBI's monthly sheet (older saved months only carry the two counts).
  const coverageProducts = Array.isArray(productCoverage.products) ? productCoverage.products : [];
  const reconciledProducts = Number(productCoverage.reconciled ?? (Number(productCoverage.with_data||0) + Number(productCoverage.monthly_control||0)));
  const reconciledCommission = productCoverage.reconciled_commission ?? coverageProducts.filter(p => p.status !== 'DATA_NOT_AVAILABLE').reduce((t,p) => t + Number(p.bc_commission||0), 0);
  const noDataProducts = (Array.isArray(productCoverage.products) ? productCoverage.products : []).filter(p => p.status === 'DATA_NOT_AVAILABLE'
    && (type === 'All Transaction Types' || type === p.product)
    && (!search || p.product.toLowerCase().includes(search.trim().toLowerCase()) || 'data not available'.includes(search.trim().toLowerCase())));
  // Types that exist only in the source file (the bank has no line for them, e.g. PPF SSA TXN) are not part of the BC-product reconciliation:
  // they are listed separately so the table lines up with the BC report, and the bank paying nothing for them is still visible.
  const sourceOnlyTypes = visibleTypes.filter(r => r.reportBaseTotal == null && r.reportCommissionTotal == null && Number(r.txns || 0) > 0);
  const bcLinkedTypes = visibleTypes.filter(r => !sourceOnlyTypes.includes(r));
  const typeTableCount = noDataProducts.length + bcLinkedTypes.length + (showRuralInTypeTable ? 1 : 0) + (showDfsInTypeTable ? 1 : 0) + (showWomenInTypeTable ? 1 : 0) + (showTabInTypeTable ? 1 : 0) + (showLoanLeadInTypeTable ? Math.max(1, loanLeadBcProducts.length) : 0) + (showApyInTypeTable ? apyBcProducts.length : 0) + (showPrinterReimbursementInTypeTable ? 1 : 0) + (showMatmInTypeTable ? 1 : 0) + (showPenaltyInTypeTable ? 1 : 0);
  const topCsps = [...visibleCsps].sort((a,b)=>Math.abs(Number(b.variance||0))-Math.abs(Number(a.variance||0))).slice(0,8);
  const topTypes = [...visibleTypes].sort((a,b)=>Number(b.txns||0)-Number(a.txns||0)).slice(0,8);
  const maxType = Math.max(1,...topTypes.map(x=>Number(x.txns||0)));
  // The search box filters every table on this page (rows only: the totals and KPIs above stay those of the whole month).
  const q = String(search||'').trim().toLowerCase();
  const hit = (...values) => !q || values.some(v => String(v ?? '').toLowerCase().includes(q));
  const sourceRows = [...sourceTypeData].filter(r => hit(r.type)).sort((a,b)=>Number(b.txns||0)-Number(a.txns||0)).slice(0,7);
  const auditOk = Number(summary?.condition_audit?.ok || 0);
  const auditFail = Number(summary?.condition_audit?.condition_fail ?? summary?.condition_audit?.failed ?? summary?.condition_audit?.error ?? 0);
  const allProductRows = Array.isArray(summary?.product_wise_commission) ? summary.product_wise_commission : [];
  const productRows = allProductRows.filter(r => hit(r.product, r.is_penalty ? 'penalty' : 'product / service'));
  const initialDepositCalc = summary?.initial_deposit_conditional_calculation || {};
  const allInitialDepositSlabs = Array.isArray(initialDepositCalc.slabs) ? initialDepositCalc.slabs : [];
  const initialDepositSlabs = hit('initial deposit') ? allInitialDepositSlabs : allInitialDepositSlabs.filter(r => hit(r.label));
  const loanLeadRows = (loanLeadCommission?.match_rows || []).filter(r => hit(r.csp_id, r.loan_product, 'loan lead generation'));
  const dfsRows = (dfsCommission?.rows || []).filter(r => hit(r.csp_id, r.csp_name, r.bc_csp_name, 'dfs priorities incentive'));
  const productGross = summary?.product_commission_gross ?? grossCommission;
  const productPenalty = summary?.product_commission_penalty ?? penalty;
  const productNet = summary?.product_commission_total_after_penalty ?? netPayable;

  if (!summary) return <>
    <div className="rr-empty-state">
      <div className="rr-empty-icon"><Gauge size={28}/></div>
      <div><span className="rr-overline">RECONCILIATION WORKSPACE</span><h2>Ready to reconcile</h2><p>{dataError || 'Upload the successful transaction file, BC commission report and approved SBI rate master, then run reconciliation.'}</p></div>
      <button className="rr-btn rr-primary" onClick={()=>onNavigate('Data Upload')}><Upload size={16}/> Open data controls</button>
    </div>

  </>;

  return <div className="rr-dashboard">
    <div className="rr-filterbar">
      <div className="rr-filter-left">
        <div className="rr-search"><Search size={16}/><input autoComplete="off" placeholder="Search CSP or transaction type" value={search} onChange={e=>setSearch(e.target.value)}/>{search&&<button onClick={()=>setSearch('')}><X size={14}/></button>}</div>
        <span className={`rr-health ${healthTone}`}><i/> {health}</span>
      </div>
      <div className="rr-filter-right">
        <span className="rr-period"><Clock3 size={14}/><b>{period}</b></span>
        <ExportMenu onPdf={onExportPdf} onExcel={onExport} pdfBusy={pdfBusy} exportBusy={exportBusy}/>
      </div>
    </div>

    {dataError && <div className="rr-alert"><AlertTriangle size={17}/><div><b>Data control warning</b><span>{dataError}</span></div></div>}

    <section className="rr-hero">
      <div className="rr-hero-main">
        <div className="rr-overline light">EKO × SBI · REVENUE RECONCILIATION</div>
        <h2>Financial control tower</h2>
        <p>One view of source coverage, reconciliation status, commission exposure and the exceptions that require investigation.</p><small style={{display:'block',marginTop:6,color:'rgba(255,255,255,.75)'}}>Headline = matched ÷ total for the included current-period control populations. Women CSP Rule 24 remains a separate monthly financial KPI. Transaction-count and financial commission match rates are also shown separately.</small>
        <div className="rr-hero-tags"><span><ShieldCheck size={14}/> SBI rule controlled</span><span><Database size={14}/> Source controlled</span><span><SearchCheck size={14}/> Audit trace enabled</span></div>
        {extendedControlsAvailable && <div className="rr-hero-auditline" aria-label="Reconciliation rate details">
          <span><b>Uploaded-control rate</b> {displayedHeroRate.toFixed(1)}% <em>({fmt(heroMatchedGroups)} / {fmt(heroControlGroups)} controls)</em></span>
          <span><b>Transactions only</b> {matchRate.toFixed(1)}%</span>
          <span><b>Rural</b> {fmt(ruralMatched)} / {fmt(ruralGroups)}</span>
          <span><b>DFS</b> {fmt(summary?.dfs_control_matched_groups || 0)} / {fmt(summary?.dfs_control_groups || 0)}{summary?.dfs_headline_included === false && summary?.dfs_control_groups > 0 ? ' · excluded from headline (CSP IDs unresolved)' : ''}</span>
          <span><b>PMJJBY/PMSBY</b> {summary?.social_security_control_status === 'READY' ? `${fmt(summary?.social_security_matched_controls || 0)} / ${fmt(summary?.social_security_control_groups || 0)}` : (summary?.social_security_control_status || 'N/A')}</span>
          <span><b>Passbook Printing</b> {summary?.passbook_printing_control_status === 'READY' ? `${fmt(summary?.passbook_printing_matched_controls || 0)} / ${fmt(summary?.passbook_printing_control_groups || 0)}` : (summary?.passbook_printing_control_status || 'N/A')}</span>
          <span><b>Women CSP Rule 24</b> {summary?.women_csp_control_status === 'READY' ? `${fmt(summary?.women_csp_matched_controls || 0)} matched / ${fmt(summary?.women_csp_control_groups || 0)} eligible/paid controls` : (summary?.women_csp_control_status || 'N/A')}</span>
          {apySummary && <span><b>APY (quarterly)</b> {fmt(apySummary.matched || 0)} / {fmt(apySummary.control_groups || 0)} CSPs match the enrolment sheet · included in the uploaded-control rate</span>}
          <span><b>Loan Lead Generation</b> {summary?.loan_lead_control_groups > 0 ? `${fmt(summary?.loan_lead_control_matched_groups || 0)} / ${fmt(summary?.loan_lead_control_groups || 0)} controls · ${summary?.loan_lead_control_status || 'PROVISIONAL'}` : (summary?.loan_lead_control_status || 'SOURCE_REQUIRED')}</span>
        </div>}
      </div>
      <div className="rr-hero-score">
        <div className="rr-score-ring" aria-label={`${displayedHeroRate.toFixed(1)} percent controlled rate`}><svg viewBox="0 0 42 42" aria-hidden="true"><circle cx="21" cy="21" r="15.9155" fill="none" stroke="rgba(255,255,255,.15)" strokeWidth="3.5"/><circle cx="21" cy="21" r="15.9155" fill="none" stroke="white" strokeWidth="3.5" strokeLinecap="round" strokeDasharray={`${Math.min(100,Math.max(0,heroRate))} ${100-Math.min(100,Math.max(0,heroRate))}`} strokeDashoffset="25"/></svg><div><b>{displayedHeroRate.toFixed(1)}%</b></div></div>
      </div>
    </section>

    <section className="rr-kpis">
      <div className="rr-kpi"><div className="rr-kpi-icon blue"><Database size={18}/></div><span>Total transaction amount</span><strong>{money0(transactionAmount)}</strong><small>Successful transaction source</small></div>
      <div className="rr-kpi"><div className="rr-kpi-icon teal"><CircleDollarSign size={18}/></div><span>Successful transactions</span><strong>{fmt(successful)}</strong><small>{fmt(successful)} source rows</small></div>
      <div className="rr-kpi" {...clickable}><div className="rr-kpi-icon red"><TrendingUp size={18}/></div><span>Penalty / deduction</span><strong>{penalty==null?'N/A':money2(penalty)}</strong><small>{penalty==null?'Evidence unavailable':'Verified from BC source · click for details'}</small></div>
      <div className="rr-kpi"><div className="rr-kpi-icon indigo"><WalletCards size={18}/></div><span>BC net payable</span><strong>{netPayable==null?'N/A':money2(netPayable)}</strong><small>Gross commission less verified penalty</small></div>
    </section>




    <section className="rr-main-grid rr-main-grid-single">
      <div className="rr-card rr-health-card">
        <div className="rr-card-head"><div><span className="rr-overline">RECONCILIATION HEALTH</span><h3>Overall control group outcome</h3><p>{allSourceRateAvailable ? `All-source control KPI: ${(summary?.all_source_control_included_categories || []).join(' + ') || 'current-period ready sources'}. Women CSP Rule 24 is shown separately.` : overallRateAvailable ? 'Core control KPI: transaction + Rural controls. DFS and other supplemental sources are shown separately unless included in the all-source KPI.' : 'Transaction-only control KPI; supplemental control sources are not currently ready.'}</p><small className="rr-muted">Adding a rule or uploading a source does not automatically increase the match rate: a control counts as matched only when the current-period source comparison satisfies that category’s matching rule.</small></div></div>
        <div className="rr-health-layout"><div className="rr-donut"><ResponsiveContainer width="100%" height={190}><PieChart><Pie data={[{name:'Reconciled',value:healthMatchedGroups},{name:'Exceptions',value:healthExceptionGroups}]} innerRadius={61} outerRadius={80} paddingAngle={3} dataKey="value"><Cell fill="#0f766e"/><Cell fill="#f59e0b"/></Pie><Tooltip formatter={(v,n)=>[fmt(v),n]}/></PieChart></ResponsiveContainer><div><b>{displayedHealthRate.toFixed(1)}%</b><span>{allSourceRateAvailable ? 'all included source controls' : overallRateAvailable ? 'transactions + Rural controls' : 'transaction controls'}</span></div></div><div className="rr-health-stats"><div><i className="dot-green"/><span>Matched control groups</span><b>{fmt(healthMatchedGroups)}</b></div><div><i className="dot-amber"/><span>Exception control groups</span><b>{fmt(healthExceptionGroups)}</b></div><div><i className="dot-red"/><span>Transaction count mismatch groups</span><b>{fmt(countMismatch)}</b></div><div><i className="dot-blue"/><span>Approved-rule transactions (rows)</span><b>{fmt(approvedTransactions)}</b></div></div></div>
      </div>
    </section>

    <section className="rr-control-strip">
      <div><div className="rr-control-icon green"><CheckCircle2 size={16}/></div><span>Approved rule coverage</span><b>{ruleCoverage.toFixed(1)}%</b><small>{fmt(approvedTransactions)} settlement-approved / {fmt(successful)} successful</small></div>
      <div><div className="rr-control-icon blue"><Settings2 size={16}/></div><span>Rate master gaps</span><b>{fmt(rateMissing)}</b><small>Approved rule mapping required</small></div>
      <div><div className="rr-control-icon teal"><ShieldCheck size={16}/></div><span>Rural Commission controls</span><b>{ruralAvailable ? `${fmt(ruralMatched)} / ${fmt(ruralGroups)}` : 'N/A'}</b><small>{ruralAvailable ? 'Matched / total Rural CSP controls; tracked separately' : 'Current-period Rural CSP source required'}</small></div>
    </section>

    <section className="rr-settlement-bridge">
      <div className="rr-card">
        <div className="rr-card-head"><div><span className="rr-overline">BC SETTLEMENT BRIDGE</span><h3>Gross commission → penalty → net payable</h3><p>Direct control from the uploaded BC workbook. Penalty is shown separately and is never mixed into transaction commission reconciliation.</p></div><span className={`rr-status ${summary?.penalty_assessment?.is_verified?'good':'warn'}`}>{summary?.penalty_assessment?.is_verified?'Verified':'Evidence required'}</span></div>
        <div className="rr-bridge-grid">
          <div className="rr-financial-number"><span>BC gross commission</span><b>{grossCommission==null?'N/A':money2(grossCommission)}</b><small>Uploaded BC source control</small></div>
          <div className="rr-financial-number penalty" {...clickable}><span>Penalty / deduction</span><b>{penalty==null?'N/A':`−${money2(penalty)}`}</b><small>{summary?.penalty_assessment?.source || 'Penalty evidence required'}</small></div>
          <div className="rr-financial-number emphasis"><span>BC net payable</span><b>{netPayable==null?'N/A':money2(netPayable)}</b><small>Gross commission − verified penalty</small></div>
        </div>
        <div className="rr-control-foot"><span><ShieldCheck size={14}/> Workbook internal control: <b>{summary?.bc_workbook_internal_control_status || 'N/A'}</b></span><span>Transaction value: <b>{money2(transactionAmount)}</b></span></div>
      </div>
    </section>

    <section className="rr-card rr-product-commission-card">
      <div className="rr-card-head">
        <div><span className="rr-overline">PRODUCT-WISE COMMISSION</span><h3>Actual commission by product / service</h3><p>Directly grouped from the uploaded BC Commission source. Penalty is kept separate from product commission.</p></div>
        <span className="rr-status good">Source controlled</span>
      </div>
      <div className="rr-product-summary">
        <div className="rr-financial-number"><span>Total BC commission</span><b>{productGross==null?'N/A':money2(productGross)}</b><small>Gross amount reported by BC</small></div>
        <div className="rr-financial-number penalty" {...clickable}><span>Penalty / deduction</span><b>{productPenalty==null?'N/A':`−${money2(productPenalty)}`}</b><small>Excluded from product commission total</small></div>
        <div className="rr-financial-number emphasis"><span>Total commission after penalty</span><b>{productNet==null?'N/A':money2(productNet)}</b><small>Gross commission − verified penalty</small></div>
      </div>
      <div className="rr-product-table-wrap">
        <table className="rr-product-table"><thead><tr><th>#</th><th>Product / Service</th><th>Commission</th><th>Share of Gross</th><th>Classification</th></tr></thead>
          <tbody>{productRows.map((row,i)=><tr key={`${row.product}-${i}`}><td>{i+1}</td><td><b>{row.product}</b></td><td><strong>{money2(row.commission)}</strong></td><td>{Number(row.share_pct||0).toFixed(2)}%</td><td><span className={`rr-product-badge ${row.is_penalty?'penalty':'product'}`}>{row.is_penalty?'Penalty':'Product / Service'}</span></td></tr>)}
          {productRows.length===0&&<tr><td colSpan="5" className="rr-no-data">{allProductRows.length ? 'No product matches the search.' : 'No product-wise commission data available from the current BC source.'}</td></tr>}</tbody>
        </table>
      </div>
      <div className="rr-control-foot"><span><ShieldCheck size={14}/> {fmt(allProductRows.filter(x=>!x.is_penalty).length)} product/service categories</span><span>Source total: <b>{productGross==null?'N/A':money2(productGross)}</b></span></div>
    </section>

    <section className="rr-card rr-type-reconciliation-card">
      <div className="rr-card-head">
        <div><span className="rr-overline">TRANSACTION TYPE RECONCILIATION</span><h3>Complete transaction-type control</h3><p>All successful transaction types are compared at CSP + transaction-type level. Count and commission controls use only comparable populations.</p></div>
        <button className="rr-text-btn" onClick={onExport}>Export full report <Download size={14}/></button>
      </div>
      <div className="rr-type-summary-strip">
        <div><span>Transaction types / controls</span><b>{fmt(typeTableCount)}</b></div>
        {sourceOnlyTypes.length>0 && <div><span>Source types with no BC line</span><b className="warn-text">{fmt(sourceOnlyTypes.length)}</b><small>{fmt(sourceOnlyTypes.reduce((t,r)=>t+Number(r.txns||0),0))} source transactions · bank paid nothing</small></div>}
        <div><span>Missing commission</span><b className={missingCommission>0?'warn-text':''}>{fmt(missingCommission)}</b></div>
        {Number(productCoverage.total||0)>0 && <div><span>Products in BC report</span><b>{fmt(productCoverage.total)}</b></div>}
        {Number(productCoverage.total||0)>0 && <div><span>Products reconciled</span><b>{fmt(reconciledProducts)}</b><small>bank paid {money2(reconciledCommission)}</small></div>}
        {Number(productCoverage.total||0)>0 && <div><span>Data not available</span><b className={Number(productCoverage.data_not_available||0)>0?'warn-text':''}>{fmt(productCoverage.data_not_available||0)}</b><small>bank paid {money2(productCoverage.data_not_available_commission||0)}</small></div>}
      </div>
      <div className="rr-type-table-wrap">
        <table className="rr-type-table"><thead><tr><th>Transaction Type</th><th>Success Txns</th><th>BC Count</th><th>Count Diff</th><th>Expected ₹</th><th>Actual ₹</th><th>Variance ₹</th><th>Status</th></tr></thead>
          <tbody>{[...bcLinkedTypes].sort((a,b)=>{const av=Math.abs(Number(a.countVariance||0)); const bv=Math.abs(Number(b.countVariance||0)); return bv-av || Number(b.txns||0)-Number(a.txns||0)}).map((r,i)=>{
            const cd=Number(r.countVariance||0);
            const exp=r.type==='PASSBOOK PRINTING' ? (r.expected ?? null) : (r.verifiedExpected ?? r.expected);
            const act=r.actual;
            const gap=r.variance;
            const statusLabel=Math.abs(cd)>0 ? 'Count mismatch' : (act==null && Number(r.txns||0)>0 ? 'Missing commission' : (r.expectedStatus||'Review'));
            const statusClass=statusLabel==='Matched'?'good':statusLabel==='Count mismatch'||statusLabel==='Missing commission'?'warn':'neutral';
            return <tr key={r.type||i}><td><b>{r.type}</b><small>{r.type==='PASSBOOK PRINTING'?'CSP-wise passbook count control':`${fmt(r.amount)} transaction value`}</small></td><td>{fmt(r.txns)}</td><td>{r.reportBase==null?'N/A':fmt(r.reportBase)}</td><td className={Math.abs(cd)>0?'warn-text':''}>{r.countVariance==null?'N/A':(cd>0?`+${fmt(cd)}`:fmt(cd))}</td><td>{exp==null?(r.type==='INITIAL DEPOSIT'?'KYC/OVD required':r.type==='PASSBOOK PRINTING'?'Rate/geography unresolved':'N/A'):money2(exp)}</td><td>{act==null?'N/A':money2(act)}</td><td className={gap!=null&&Math.abs(Number(gap))>0.005?(Number(gap)>0?'warn-text':'good-text'):''}>{gap==null?(r.type==='INITIAL DEPOSIT'?'Conditional':r.type==='PASSBOOK PRINTING'?'Needs source/rate':'N/A'):signed(gap)}</td><td><span className={`rr-type-status ${statusClass}`}>{r.type==='INITIAL DEPOSIT'&&exp==null?'KYC/OVD evidence required':r.type==='PASSBOOK PRINTING'?(exp==null?'Rate/geography unresolved':'Provisional · cap unverified'):statusLabel}</span></td></tr>
          })}
          {showPenaltyInTypeTable && (() => { const pr = penaltyInfo.sheet_reconciliation; return <tr key="csp-inactivity-penalty-control" className="rr-rural-monthly-control">
            <td><b>PENALTY FOR CSP INACTIVITY</b><small>{pr ? 'Penalty sheet in the BC workbook vs penalty lines deducted · matched CSP by CSP' : 'SBI deduction · ₹1,000 per penalised CSP · not a transaction count'}</small></td>
            <td>{pr ? fmt(pr.sheet_csp_count) : 'N/A'}<small>{pr ? 'CSPs in the Inactive CSP Penalty sheet' : 'No successful-transaction source'}</small></td>
            <td>{fmt(penaltyInfo.rows)}<small>penalised CSP lines in BC report</small></td>
            <td>{pr ? fmt(Number(penaltyInfo.rows||0) - Number(pr.sheet_csp_count||0)) : 'N/A'}<small>{pr ? 'BC lines − penalty-sheet CSPs' : 'Deduction, not a transaction count'}</small></td>
            <td>{pr ? `−${money2(pr.sheet_amount)}` : 'N/A'}<small>{pr ? 'per Inactive CSP Penalty sheet' : 'Inactivity evidence not in sources'}</small></td>
            <td>{penaltyInfo.amount == null ? 'N/A' : `−${money2(penaltyInfo.amount)}`}<small>deducted by BC</small></td>
            <td>{pr ? signed(Number(pr.difference||0)) : 'N/A'}</td>
            <td><span className={`rr-type-status ${pr ? (pr.status === 'MATCHED' ? 'good' : 'warn') : 'neutral'}`}>{pr ? (pr.status === 'MATCHED' ? `${fmt(pr.matched_csps)} CSPs matched` : `${fmt(pr.mismatched_csps)} CSPs differ`) : 'Deduction'}<small>{pr ? 'Both are bank statements; no inactivity rule is recalculated' : 'Same amount as the settlement bridge'}</small></span></td>
          </tr>; })()}
          {showPrinterReimbursementInTypeTable && <tr key="passbook-printer-cost-reimbursement-control" className="rr-rural-monthly-control">
            <td><b>PASSBOOK PRINTER COST REIMBURSEMENT</b><small>SBI monthly reimbursement · ₹610 per active and deployed printer-month</small></td>
            <td>{printerReimbursementControl.actual_paid_printer_months == null ? 'N/A' : fmt(printerReimbursementControl.actual_paid_printer_months)}<small>BC-reported paid printer-months; not eligibility proof</small></td>
            <td>{printerReimbursementControl.actual_paid_printer_months == null ? 'N/A' : fmt(printerReimbursementControl.actual_paid_printer_months)}<small>reported paid units</small></td>
            <td>N/A<small>Monthly reimbursement, not a transaction count</small></td>
            <td>{printerReimbursementControl.amount == null ? 'Evidence required' : money2(printerReimbursementControl.amount)}</td>
            <td>{printerReimbursementControl.actual_amount == null ? 'N/A' : money2(printerReimbursementControl.actual_amount)}</td>
            <td>{printerReimbursementControl.amount == null || printerReimbursementControl.actual_amount == null ? 'N/A' : signed(Number(printerReimbursementControl.actual_amount) - Number(printerReimbursementControl.amount))}</td>
            <td><span className="rr-type-status warn">{printerReimbursementControl.status || 'EVIDENCE REQUIRED'}<small>Upload independent active/deployed printer roster</small></span></td>
          </tr>}
          {showRuralInTypeTable && <tr key="rural-commission-monthly-control" className="rr-rural-monthly-control">
            <td><b>RURAL COMMISSION</b><small>Monthly CSP incentive control · not a transaction count</small></td>
            <td>{ruralAvailable ? fmt(ruralGroups) : 'N/A'}<small>{ruralAvailable ? 'CSP controls' : (ruralCommission?.message || 'Upload current-period Rural CSP list')}</small></td>
            <td>{ruralAvailable ? fmt(ruralPaidCspCount) : 'N/A'}<small>{ruralAvailable ? 'paid CSPs' : 'Awaiting BC data'}</small></td>
            <td>N/A<small>Different measurement unit</small></td>
            <td>{!ruralAvailable || ruralExpectedAmount==null?'N/A':money2(ruralExpectedAmount)}</td>
            <td>{!ruralAvailable || ruralActualAmount==null?'N/A':money2(ruralActualAmount)}</td>
            <td>N/A<small>Eligibility/short-pay shown below</small></td>
            <td><span className={`rr-type-status ${ruralAvailable ? 'neutral' : 'warn'}`}>{ruralAvailable ? 'Reconciled with SBI Rural CSP sheet' : (ruralCommission?.status || 'Rural source required')}</span></td>
          </tr>}
          {showWomenInTypeTable && <tr key="women-csp-incentive-control" className="rr-rural-monthly-control">
            <td><b>WOMEN CSP INCENTIVE</b><small>SBI Rule 24 · monthly CSP incentive, not a transaction count</small></td>
            <td>{fmt(summary?.women_csp_control_groups || 0)}<small>eligible/paid CSP controls</small></td>
            <td>{fmt(summary?.women_csp_matched_controls || 0)}<small>matched CSP controls</small></td>
            <td>N/A<small>Monthly incentive, not transaction count</small></td>
            <td>{summary?.women_csp_expected_total==null?'N/A':money2(summary.women_csp_expected_total)}</td>
            <td>{summary?.women_csp_actual_total==null?'N/A':money2(summary.women_csp_actual_total)}</td>
            <td>{summary?.women_csp_variance_total==null?'N/A':signed(summary.women_csp_variance_total)}</td>
            <td><span className={`rr-type-status ${summary?.women_csp_control_status==='READY' && Number(summary?.women_csp_control_groups||0)===Number(summary?.women_csp_matched_controls||0) ? 'good' : 'warn'}`}>{summary?.women_csp_control_status==='READY' ? `${fmt(summary?.women_csp_matched_controls||0)} matched / ${fmt(Math.max(0,Number(summary?.women_csp_control_groups||0)-Number(summary?.women_csp_matched_controls||0)))} exceptions` : (summary?.women_csp_control_status || 'Current-period source required')}</span></td>
          </tr>}
          {showTabInTypeTable && <tr key="tab-financial-transaction-incentive-control" className="rr-rural-monthly-control">
            <td><b>TAB FINANCIAL TRANSACTION INCENTIVE</b><small>SBI permanent rule · ₹5 per eligible transaction, m-ATM excluded, ₹1,000 per CSP/month cap</small></td>
            <td>{tabAvailable ? fmt(tabSummary.control_groups || 0) : 'N/A'}<small>{tabAvailable ? 'CSP-month controls' : (tabCommission?.message || 'Upload current-period TAB incentive CSP/count sheet')}</small></td>
            <td>{tabAvailable ? fmt(tabSummary.matched || 0) : 'N/A'}<small>{tabAvailable ? 'matched controls' : 'Awaiting TAB + BC sources'}</small></td>
            <td>N/A<small>Monthly incentive, not transaction count variance</small></td>
            <td>{!tabAvailable || tabSummary.expected_total==null ? 'N/A' : money2(tabSummary.expected_total)}</td>
            <td>{!tabAvailable || tabSummary.actual_total==null ? 'N/A' : money2(tabSummary.actual_total)}</td>
            <td>{!tabAvailable || tabSummary.variance_actual_minus_expected==null ? 'N/A' : signed(tabSummary.variance_actual_minus_expected)}</td>
            <td><span className={`rr-type-status ${tabAvailable && Number(tabSummary.matched||0)===Number(tabSummary.control_groups||0) ? 'good' : 'warn'}`}>{tabAvailable ? `${fmt(tabSummary.matched||0)} matched / ${fmt(Math.max(0,Number(tabSummary.control_groups||0)-Number(tabSummary.matched||0)))} exceptions` : (tabCommission?.status || 'TAB source required')}</span></td>
          </tr>}
          {showLoanLeadInTypeTable && loanLeadBcProducts.map(p => <tr key={`loan-lead-${p.product}`} className="rr-rural-monthly-control">
            <td><b>{p.product}</b><small>Loan lead commission on sanction limit · paid by the bank on {fmt(p.csp_count || 0)} CSPs</small></td>
            <td>{loanLeadAvailable ? fmt(loanLeadSummary.unique_lead_count || 0) : 'N/A'}<small>{loanLeadAvailable ? 'unique leads in the loan lead sheet (all loan products)' : (loanLeadCommission?.message || 'Upload current-period Loan Lead sheet')}</small></td>
            <td>{p.bc_count==null ? 'N/A' : fmt(p.bc_count)}<small>BC count</small></td>
            <td>N/A<small>Lead count is not a transaction count</small></td>
            <td>N/A<small>Sanction limit needed to compute</small></td>
            <td>{p.bc_commission==null ? 'N/A' : money2(p.bc_commission)}<small>BC commission</small></td>
            <td>N/A<small>Amount variance blocked until sanction base + GST treatment verified</small></td>
            <td><span className="rr-type-status warn">Sanction data required<small>Details below</small></span></td>
          </tr>)}
          {showApyInTypeTable && apyBcProducts.map(p => { const isRecovery = /RECOVERY/.test(String(p.product).toUpperCase()); return <tr key={`apy-${p.product}`} className="rr-rural-monthly-control">
            <td><b>{p.product}</b><small>{isRecovery ? 'Earlier APY payments taken back by the bank' : `Atal Pension Yojana · paid quarterly on ${fmt(p.csp_count || 0)} CSPs`}</small></td>
            <td>{isRecovery ? (apySummary ? fmt(apySummary.recovery_csp_count || 0) : 'N/A') : fmt(apySummary?.achieved_total || 0)}<small>{isRecovery ? 'CSPs with a recovery (earlier enrolments)' : 'enrolments in the quarterly APY sheet'}</small></td>
            <td>{p.bc_count==null ? 'N/A' : fmt(p.bc_count)}<small>BC count</small></td>
            <td>{isRecovery || !apySummary ? 'N/A' : `${Number(apySummary.count_difference_bc_minus_sheet||0)>0?'+':''}${fmt(apySummary.count_difference_bc_minus_sheet||0)}`}<small>{isRecovery ? '' : 'bank count − sheet'}</small></td>
            <td>{isRecovery || !apySummary ? 'N/A' : money2(apySummary.expected_commission_total)}<small>{isRecovery ? (apySummary?.recovery_rate_avg!=null ? `avg ₹${Math.abs(apySummary.recovery_rate_avg)} per enrolment taken back` : '') : `sheet enrolments × ₹60 (SBI band ₹60–75)`}</small></td>
            <td>{p.bc_commission==null ? 'N/A' : signed(p.bc_commission)}<small>BC commission</small></td>
            <td>{isRecovery || !apySummary ? 'N/A' : signed(apySummary.difference_bank_minus_expected)}<small>{isRecovery ? (apySummary ? `net of APY ${signed(apySummary.net_paid_total)}` : 'shown apart, not netted') : (apySummary ? `claim ${money2(apySummary.claim_amount||0)} on ${fmt(apySummary.claim_csp_count||0)} CSPs` : 'details in the APY panel below')}</small></td>
            <td><span className={`rr-type-status ${!isRecovery && apySummary && Math.abs(Number(apySummary.difference_bank_minus_expected||0))<0.011 ? 'good' : 'warn'}`}>{isRecovery ? (apySummary?.recovery_rate_off_count ? `${fmt(apySummary.recovery_rate_off_count)} CSP rate(s) ≠ ₹60` : 'Recovery at ₹60 rate') : (apySummary && Math.abs(Number(apySummary.difference_bank_minus_expected||0))<0.011 ? 'Matches the sheet' : `${fmt((apySummary?.short_paid||0)+(apySummary?.not_paid||0))} CSPs paid less than the sheet`)}<small>{isRecovery ? 'Earlier quarter sheet needed to verify' : 'Differences are for SBI to explain'}</small></span></td>
          </tr>; })}
          {showLoanLeadInTypeTable && loanLeadBcProducts.length===0 && <tr key="loan-lead-generation-control" className="rr-rural-monthly-control">
            <td><b>LOAN LEAD GENERATION</b><small>SBI commission on sanction limit · Home/Vehicle 0.50%, Mudra 0.25%, Personal/P-Segment Gold/Agri Gold 0.10% + GST</small></td>
            <td>{loanLeadAvailable ? fmt(loanLeadSummary.rows || 0) : 'N/A'}<small>{loanLeadAvailable ? `${fmt(loanLeadSummary.unique_lead_count || 0)} unique leads · ${(loanLeadSummary.periods || []).join(', ')}` : (loanLeadCommission?.message || 'Upload current-period Loan Lead sheet')}</small></td>
            <td>{loanLeadAvailable ? fmt(loanLeadSummary.count_matched_groups || 0) : 'N/A'}<small>matched CSP + product count groups</small></td>
            <td>N/A<small>Lead count is not a transaction count</small></td>
            <td>{!loanLeadAvailable || loanLeadSummary.expected_base_commission_total==null ? 'N/A' : money2(loanLeadSummary.expected_base_commission_total)}<small>{loanLeadAvailable ? `${fmt(loanLeadSummary.unresolved_sanction_limit_rows || 0)} sanction limits missing` : ''}</small></td>
            <td>{!loanLeadAvailable || loanLeadSummary.actual_commission_total==null ? 'N/A' : money2(loanLeadSummary.actual_commission_total)}<small>{loanLeadAvailable ? `${fmt(loanLeadSummary.actual_commission_rows || 0)} actual payout rows · ${(loanLeadSummary.commission_periods_detected || []).join(', ')}` : 'Matching BC Report required'}</small></td>
            <td>N/A<small>Amount variance blocked until sanction base + GST treatment verified</small></td>
            <td><span className={`rr-type-status ${loanLeadAvailable && loanLeadCommission?.status==='READY' ? 'good' : 'warn'}`}>{loanLeadAvailable ? `${loanLeadSummary.actual_payout_status || 'PAYOUT_UNVERIFIED'} · ${fmt(loanLeadSummary.count_matched_groups || 0)} count matched · ${fmt(loanLeadSummary.match_status_counts?.LEAD_PAYOUT_COUNT_MISMATCH || 0)} count mismatches · ${fmt(loanLeadSummary.match_status_counts?.ACTUAL_WITHOUT_ELIGIBLE_LEAD || 0)} actual-only groups` : (loanLeadCommission?.status || 'Source required')}</span></td>
          </tr>}
          {showMatmInTypeTable && <tr key="matm-cash-incentive-control" className="rr-rural-monthly-control">
            <td><b>MATM CASH TRANSACTIONS INCENTIVE</b><small>SBI CM060 · ₹3 per financial transaction, capped at ₹1,000 per CSP/month</small></td>
            <td>{matmAvailable ? fmt(matmSummary.source_csp_controls || 0) : 'N/A'}<small>{matmAvailable ? `${fmt(matmSummary.source_transaction_count || 0)} source transactions` : (matmCommission?.message || 'Upload current-period m-ATM CSP/count sheet')}</small></td>
            <td>{matmAvailable ? fmt(matmSummary.matched || 0) : 'N/A'}<small>{matmAvailable ? `${fmt(matmSummary.control_groups || 0)} CSP controls` : 'Awaiting m-ATM + BC sources'}</small></td>
            <td>{matmAvailable ? fmt(matmSummary.bank_recognized_transactions ?? 0) : "N/A"}<small>{matmAvailable ? "BC-recognized transactions" : "Monthly incentive control unavailable"}</small></td>
            <td>{!matmAvailable || matmSummary.expected_total==null ? 'N/A' : money2(matmSummary.expected_total)}</td>
            <td>{!matmAvailable || matmSummary.actual_total==null ? 'N/A' : money2(matmSummary.actual_total)}</td>
            <td>{!matmAvailable || matmSummary.variance_actual_minus_expected==null ? 'N/A' : signed(matmSummary.variance_actual_minus_expected)}</td>
            <td><span className={`rr-type-status ${matmAvailable && Number(matmSummary.matched||0)===Number(matmSummary.control_groups||0) && Number(matmSummary.count_mismatches||0)===0 ? 'good' : 'warn'}`}>{matmAvailable ? `${fmt(matmSummary.matched||0)} commission matched / ${fmt(Math.max(0,Number(matmSummary.control_groups||0)-Number(matmSummary.matched||0)))} commission exceptions` : (matmCommission?.status || 'm-ATM source required')}<small>{matmAvailable ? `${fmt(matmSummary.count_matched||0)} count matched · ${fmt(matmSummary.count_mismatches||0)} count mismatches · source ${fmt(matmSummary.source_transaction_count||0)} vs BC ${fmt(matmSummary.bank_recognized_transactions||0)}` : 'Upload matching-period m-ATM source and BC Report'}</small></span></td>
          </tr>}
          {showDfsInTypeTable && <tr key="dfs-priorities-incentive-control" className="rr-rural-monthly-control">
            <td><b>DFS PRIORITIES INCENTIVE</b><small>Monthly CSP slab incentive · separate financial control</small></td>
            <td>{dfsAvailable ? fmt(dfsSummary.source_csp_count || 0) : 'N/A'}<small>{dfsAvailable ? 'source CSPs' : (dfsCommission?.message || 'Upload current-period DFS slab sheet')}</small></td>
            <td>{dfsAvailable ? fmt(dfsSummary.bc_csp_count || 0) : 'N/A'}<small>{dfsAvailable ? 'BC DFS CSPs' : 'Awaiting matching BC report'}</small></td>
            <td>N/A<small>Monthly incentive, not transaction count</small></td>
            <td>{!dfsAvailable || dfsExpected==null ? 'N/A' : money2(dfsExpected)}</td>
            <td>{!dfsAvailable || dfsActual==null ? 'N/A' : money2(dfsActual)}</td>
            <td>{!dfsAvailable || dfsVariance==null ? 'N/A' : signed(dfsVariance)}</td>
            <td><span className={`rr-type-status ${dfsAvailable && Number(dfsSummary.exceptions||0)===0 ? 'good' : 'warn'}`}>{dfsAvailable ? `${fmt(dfsMatched)} matched / ${fmt(dfsSummary.exceptions||0)} exceptions` : (dfsCommission?.status || 'DFS source required')}</span></td>
          </tr>}
          {noDataProducts.map(p => <tr key={`no-data-${p.product}`} className="rr-no-data-row">
            <td><b>{p.product}</b><small>Paid by the bank · no transaction data in the source files</small></td>
            <td>N/A<small>Data not available</small></td>
            <td>{p.bc_count==null ? 'N/A' : fmt(p.bc_count)}<small>BC count</small></td>
            <td>N/A</td>
            <td>N/A<small>Cannot be calculated</small></td>
            <td>{p.bc_commission==null ? 'N/A' : money2(p.bc_commission)}<small>paid to {fmt(p.csp_count||0)} CSPs</small></td>
            <td>N/A</td>
            <td><span className="rr-type-status neutral">Data not available<small>Upload the transaction data to reconcile</small></span></td>
          </tr>)}
          </tbody>
        </table>
        {visibleTypes.length===0&&!showRuralInTypeTable&&!showDfsInTypeTable&&!showWomenInTypeTable&&!showTabInTypeTable&&!showLoanLeadInTypeTable&&!showPrinterReimbursementInTypeTable&&!showMatmInTypeTable&&!showPenaltyInTypeTable&&<div className="rr-no-data">No transaction-type data available for the selected filters.</div>}
      </div>
      {(showLoanLeadInTypeTable || (q && type === 'All Transaction Types')) && loanLeadAvailable && loanLeadRows.length > 0 && <div className="rr-loan-lead-detail rr-type-table-wrap">
        <div className="rr-card-head"><div><span className="rr-overline">LOAN LEAD GENERATION DETAILS</span><h3>CSP + loan product payout matching</h3><p>Actual BC payout is matched to eligible post-sanction leads by CSP and product. Amount variance stays N/A until sanction limit and GST treatment are evidenced.</p></div></div>
        <table className="rr-type-table"><thead><tr><th>Period</th><th>CSP ID</th><th>Loan product</th><th>Eligible leads</th><th>BC units</th><th>Expected base ₹</th><th>Actual ₹</th><th>Variance ₹</th><th>Match status</th></tr></thead>
          <tbody>{loanLeadRows.map((r,i)=><tr key={`${r.period}-${r.csp_id}-${r.loan_product}-${i}`}><td>{r.period || 'N/A'}</td><td>{r.csp_id}</td><td>{r.loan_product}</td><td>{fmt(r.eligible_sanctioned_leads || 0)}<small>{r.lead_ids || 'No eligible source lead'}</small></td><td>{r.actual_reported_units==null?'N/A':fmt(r.actual_reported_units)}</td><td>{r.expected_base_commission==null?'N/A':money2(r.expected_base_commission)}</td><td>{r.actual_commission==null?'N/A':money2(r.actual_commission)}</td><td>{r.variance==null?'N/A':signed(r.variance)}</td><td><span className={`rr-type-status ${String(r.status).startsWith('COUNT_MATCH')?'neutral':'warn'}`}>{r.status}</span></td></tr>)}</tbody>
        </table>
      </div>}
      {(showDfsInTypeTable || (q && type === 'All Transaction Types')) && dfsAvailable && dfsRows.length > 0 && <div className="rr-loan-lead-detail rr-type-table-wrap">
        <div className="rr-card-head"><div><span className="rr-overline">DFS PRIORITIES INCENTIVE DETAILS</span><h3>CSP-wise slab payout matching</h3><p>Expected = SBI slab amount for the slab in the DFS sheet; actual = DFS PRIORITIES INCENTIVE paid in the BC report. Exceptions are listed first.</p></div></div>
        <table className="rr-type-table"><thead><tr><th>CSP ID</th><th>CSP name</th><th>Slab</th><th>Expected ₹</th><th>BC paid ₹</th><th>Difference ₹</th><th>Status</th></tr></thead>
          <tbody>{[...dfsRows].sort((a,b)=>(['MATCHED','NO_INCENTIVE_DUE'].includes(a.status))-(['MATCHED','NO_INCENTIVE_DUE'].includes(b.status)) || String(a.csp_id||'').localeCompare(String(b.csp_id||''))).map((r,i)=><tr key={`dfs-${r.csp_id||'unresolved'}-${i}`}>
            <td>{r.csp_id || <small>Not identified</small>}</td>
            <td>{r.csp_name || r.bc_csp_name || '—'}{r.bc_csp_name && r.csp_name && r.bc_csp_name.replace(/\s+/g,' ').toUpperCase() !== String(r.csp_name).replace(/\s+/g,' ').toUpperCase() && <small>BC: {r.bc_csp_name}</small>}</td>
            <td>{r.slab ? String(r.slab).replace('SLAB-','Slab-') : '—'}</td>
            <td>{r.expected_incentive==null ? 'N/A' : money2(r.expected_incentive)}</td>
            <td>{r.actual_commission==null ? 'N/A' : money2(r.actual_commission)}</td>
            <td>{r.variance_actual_minus_expected==null ? 'N/A' : signed(r.variance_actual_minus_expected)}</td>
            <td><span className={`rr-type-status ${['MATCHED','NO_INCENTIVE_DUE'].includes(r.status) ? 'good' : 'warn'}`}>{String(r.status||'').replaceAll('_',' ').toLowerCase()}</span></td>
          </tr>)}</tbody>
        </table>
      </div>}
      {sourceOnlyTypes.length>0 && <div className="rr-loan-lead-detail rr-type-table-wrap" data-testid="source-only-types">
        <div className="rr-card-head"><div><span className="rr-overline">SOURCE-ONLY TYPES</span><h3>In the transaction file, not in the BC report</h3><p>The bank has no commission line for these types, so they are not counted in the BC-product reconciliation above. Check whether SBI pays commission on them.</p></div></div>
        <table className="rr-type-table"><thead><tr><th>Transaction Type</th><th>Success Txns</th><th>Amount ₹</th><th>Status</th></tr></thead>
          <tbody>{sourceOnlyTypes.map(r=><tr key={`source-only-${r.type}`}><td><b>{r.type}</b><small>No line in the BC report</small></td><td>{fmt(r.txns||0)}</td><td>{money2(r.amount||0)}</td><td><span className="rr-type-status warn">No BC commission<small>Rule/rate not available</small></span></td></tr>)}</tbody>
        </table>
      </div>}
      <div className="rr-card-foot"><span>Showing all comparable and non-comparable transaction types from the current reconciliation run.</span><button className="rr-btn rr-secondary small" onClick={onShowFilters}><Filter size={14}/> Filter by type (Transaction Analysis)</button></div>
    </section>

    <section className="rr-card rr-product-commission-card">
      <div className="rr-card-head">
        <div><span className="rr-overline">INITIAL DEPOSIT · CM001–CM006</span><h3>Initial Deposit amount-slab calculation</h3><p>Slabs are calculated from the current successful-transaction upload. e-KYC and OVD totals are conditional scenarios only until account-level KYC evidence is supplied.</p></div>
        <span className={`rr-status ${initialDepositCalc.status==='CONDITIONAL_KYC_EVIDENCE_REQUIRED'?'warn':'good'}`}>{initialDepositCalc.status==='CONDITIONAL_KYC_EVIDENCE_REQUIRED'?'KYC evidence required':'Source status'}</span>
      </div>
      <div className="rr-product-summary">
        <div className="rr-financial-number"><span>Initial Deposit transactions</span><b>{fmt(initialDepositCalc.successful_transactions||0)}</b><small>{fmt(initialDepositCalc.unique_csps||0)} CSPs · deposit amount {money2(initialDepositCalc.amount_total||0)}</small></div>
        <div className="rr-financial-number"><span>e-KYC scenario</span><b>{initialDepositCalc.conditional_ekyc_total==null?'N/A':money2(initialDepositCalc.conditional_ekyc_total)}</b><small>CM001–CM004; not verified payable commission</small></div>
        <div className="rr-financial-number"><span>Non-e-KYC + OVD scenario</span><b>{initialDepositCalc.conditional_ovd_total==null?'N/A':money2(initialDepositCalc.conditional_ovd_total)}</b><small>CM005–CM006; not verified payable commission</small></div>
      </div>
      <div className="rr-product-table-wrap"><table className="rr-product-table"><thead><tr><th>Deposit amount slab</th><th>Transactions</th><th>CSPs</th><th>Deposit amount</th><th>e-KYC scenario</th><th>OVD scenario</th></tr></thead><tbody>
        {initialDepositSlabs.map(row=><tr key={row.slab_key}><td><b>{row.label}</b></td><td>{fmt(row.transactions)}</td><td>{fmt(row.unique_csps)}</td><td>{money2(row.deposit_amount)}</td><td>{money2(row.conditional_ekyc_commission)}</td><td>{money2(row.conditional_ovd_commission)}</td></tr>)}
        {initialDepositSlabs.length===0&&<tr><td colSpan="6" className="rr-no-data">{allInitialDepositSlabs.length ? 'No slab matches the search.' : 'Upload the current successful transaction file to calculate Initial Deposit slabs.'}</td></tr>}
      </tbody></table></div>
      <div className="rr-control-foot"><span><AlertTriangle size={14}/> Verified expected commission: <b>N/A until KYC/OVD evidence is available</b></span><span>Excluded from settlement variance and reconciliation KPI</span></div>
    </section>

    <section className="rr-control-summary-grid">
      <div className="rr-card"><div className="rr-card-head"><div><span className="rr-overline">EXCEPTION BREAKDOWN</span><h3>Why groups are not reconciled</h3><p>Use these categories to prioritize investigation across all transaction types.</p></div></div><div className="rr-exception-summary">
        <div><span>Count mismatch</span><b>{fmt(countMismatch)}</b><small>{fmt(Number(summary?.count_bc_lower_groups||0))} groups: BC count lower, {fmt(Number(summary?.count_bc_lower_transactions||0))} txns to claim from bank · {fmt(Number(summary?.count_bc_higher_groups||0))} groups: BC count higher, {fmt(Number(summary?.count_bc_higher_transactions||0))} txns to verify on our side</small></div>
        {summary?.unexplained_transactions != null && <div><span>Not received (Repeat &amp; Unexplained)</span><b className={Number(summary.unexplained_transactions)>0?'warn-text':''}>{fmt(Number(summary.unexplained_transactions))}</b><small>Transactions on which commission was due but the bank did not pay: bank paid less {fmt(Number(summary.unexplained_paid_less||0))} + bank paid nothing {fmt(Number(summary.unexplained_paid_nothing||0))}, after removing {fmt(Number(summary.unexplained_repeats||0))} repeats. Counted per CSP and product, so Initial Deposit slabs are added up. Count mismatch above is per bank line and also holds control groups such as Passbook Printing, so its numbers differ. Details: Repeat &amp; Unexplained page.</small></div>}
        <div><span>Missing commission</span><b>{fmt(missingCommission)}</b><small>Bank paid nothing · claim {money2(summary?.missing_commission_claim_amount||0)} for {fmt(Number(summary?.missing_commission_claim_transactions||0))} txns · see Bank_Followup sheet in the export</small></div>
        <div><span>Mapping pending</span><b>{fmt(Number(summary?.pending_mapping_groups||0))}</b><small>Rule/mapping approval required</small></div>
        <div><span>Unmapped</span><b>{fmt(unmapped)}</b><small>No approved transaction mapping</small></div>
      </div></div>
      <div className="rr-card"><div className="rr-card-head"><div><span className="rr-overline">CSP DRILL-DOWN</span><h3>Detailed investigation</h3><p>Review control totals, transaction-type evidence and approved-rule coverage here; export the audit workbook for detailed follow-up.</p></div></div><div className="rr-drill-links"><button onClick={onExport}><Download size={15}/> Audit export <ArrowUpRight size={13}/></button></div></div>
    </section>

    <section className="rr-two-col lower">
      <div className="rr-card">
        <div className="rr-card-head"><div><span className="rr-overline">TRANSACTION MIX</span><h3>Successful transaction population</h3><p>Source-of-truth transaction types from the uploaded successful file.</p></div></div>
        <div className="rr-type-list">{sourceRows.map(r=><div className="rr-type-row" key={r.type}><div className="rr-type-label"><b>{r.type}</b><span>{fmt(r.txns)} txns · {fmt(r.csps)} CSPs</span></div><div className="rr-type-track"><i style={{width:`${Math.max(3,Math.min(100,(Number(r.txns||0)/Math.max(1,Number(sourceRows[0]?.txns||0)))*100))}%`}}/></div><strong>{sourceTypeTotal?((Number(r.txns||0)/sourceTypeTotal)*100).toFixed(1):'0.0'}%</strong></div>)}{sourceRows.length===0&&<div className="rr-no-data">No source transaction-type data available.</div>}</div>
      </div>
      <div className="rr-card">
        <div className="rr-card-head"><div><span className="rr-overline">CONTROL READINESS</span><h3>Settlement readiness</h3><p>Controls that determine whether this run is safe to review.</p></div></div>
        <div className="rr-readiness"><div className="rr-readiness-score"><b>{health}</b><span>Overall reconciliation status</span></div><div className="rr-check-list"><div><CheckCircle2 size={16}/><span>Successful source validated</span><b>PASS</b></div><div className={countMismatch>0?'attention':''}>{countMismatch>0?<AlertTriangle size={16}/>:<CheckCircle2 size={16}/>}<span>Count-level reconciliation</span><b>{countMismatch>0?'REVIEW':'PASS'}</b></div><div className={rateMissing>0||unmapped>0?'attention':''}>{rateMissing>0||unmapped>0?<AlertTriangle size={16}/>:<CheckCircle2 size={16}/>}<span>Rule / mapping coverage</span><b>{rateMissing>0||unmapped>0?'REVIEW':'PASS'}</b></div><div className={auditFail>0?'attention':''}>{auditFail>0?<AlertTriangle size={16}/>:<CheckCircle2 size={16}/>}<span>Condition audit</span><b>{auditFail>0?'REVIEW':auditOk?'PASS':'N/A'}</b></div></div></div>
      </div>
    </section>

    <section className="rr-card rr-audit-banner"><div className="rr-audit-icon"><ShieldCheck size={21}/></div><div><span className="rr-overline">AUDITABILITY</span><h3>Every number remains traceable to the uploaded sources and approved SBI rules.</h3><p>Use Reconciliation and Audit & Reports for source fingerprints, rule evidence and exportable control totals.</p></div><button className="rr-btn rr-primary" onClick={onExport}><Download size={15}/> Export audit workbook</button></section>
    {showPenalty && <PenaltyDetailsDialog periodKey={viewingHistory && periodKey && periodKey!=='current' ? periodKey : null} monthLabel={viewingHistory && periodKey && periodKey!=='current' ? periodKey : ''} onClose={()=>setShowPenalty(false)} />}
    <DfsReconciliationPanel historicalData={viewingHistory ? dfsCommission : null} viewingHistory={viewingHistory} />
    <WomenCspIncentivePanel historicalData={historicalWomenCspIncentive} viewingHistory={viewingHistory} />
    <PassbookPrintingPanel data={passbookCommission} viewingHistory={viewingHistory} />
    <MatmIncentivePanel historicalData={viewingHistory ? matmCommission : null} viewingHistory={viewingHistory} />
    <ApyQuarterlyPanel historicalData={viewingHistory ? apyCommission : null} viewingHistory={viewingHistory} />
  </div>;
}
