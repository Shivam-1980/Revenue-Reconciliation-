import React, { useEffect, useMemo, useRef, useState } from "react";
import { AlertTriangle, BarChart3, Bot, CheckCircle2, ChevronDown, CircleDollarSign, Download, FileCheck2, FileText, LayoutDashboard, ListChecks, RefreshCw, ShieldCheck, SlidersHorizontal, Table2, TrendingUp, Upload, Users, X, Zap, Database, SearchCheck, Clock3 } from "lucide-react";
import { CommandPalette, NavToggle, SearchTrigger, SecurityChecklist, TextSizeControl, ThemeControl, useCommandShortcut, useTheme, useUiScale } from "./ux.jsx";
import { useAuth } from "./auth.jsx";
import { PasswordDialog } from "./PasswordDialog.jsx";
import { API_BASE, downloadFile, friendlyApiError } from "./lib/api.js";
import { lazyView } from "./lib/lazy.js";

// Each page loads when it is first opened (smaller first download); the Dashboard is the landing page and is loaded at once.
const AIHarnessView = lazyView(() => import("./views/AIHarnessView.jsx"), "AIHarnessView");
const UnexplainedView = lazyView(() => import("./views/UnexplainedView.jsx"), "UnexplainedView");
const CspAnalysisView = lazyView(() => import("./views/AnalysisViews.jsx"), "CspAnalysisView");
const CspTypeCountsView = lazyView(() => import("./views/AnalysisViews.jsx"), "CspTypeCountsView");
const ExceptionCenterView = lazyView(() => import("./views/AnalysisViews.jsx"), "ExceptionCenterView");
const TransactionAnalysisView = lazyView(() => import("./views/AnalysisViews.jsx"), "TransactionAnalysisView");
const AuditView = lazyView(() => import("./views/DataViews.jsx"), "AuditView");
const PeriodAnalysisView = lazyView(() => import("./views/DataViews.jsx"), "PeriodAnalysisView");
const ProcessingView = lazyView(() => import("./views/DataViews.jsx"), "ProcessingView");
const SourceDataView = lazyView(() => import("./views/DataViews.jsx"), "SourceDataView");
const TransactionTraceView = lazyView(() => import("./views/DataViews.jsx"), "TransactionTraceView");
const UploadWorkspace = lazyView(() => import("./views/UploadWorkspace.jsx"), "UploadWorkspace");
import { ReconciliationView } from "./views/ReconciliationView.jsx";

export function App() {
  const { user, signOut } = useAuth();
  const [active, setActive] = useState("Dashboard");
  const [csp, setCsp] = useState("All CSPs");
  const [type, setType] = useState("All Transaction Types");
  const [status, setStatus] = useState("All Status");
  const [search, setSearch] = useState("");
  const [showFilters, setShowFilters] = useState(false);
  const [refreshing, setRefreshing] = useState(false);
  const [operationsMenuOpen, setOperationsMenuOpen] = useState(false);
  const [passwordOpen, setPasswordOpen] = useState(false);
  const [navOpen, setNavOpen] = useState(false);
  const [paletteOpen, setPaletteOpen] = useState(false);
  const ui = useUiScale();
  const theme = useTheme();
  useCommandShortcut(() => setPaletteOpen(v => !v));
  const [exporting, setExporting] = useState(false);
  const [pdfBusy, setPdfBusy] = useState(false);
  // Short message after a download or an action ({tone:'good'|'warn', text}); closes by itself.
  const [toast, setToast] = useState(null);
  const toastTimer = useRef(null);
  const showToast = (tone, text, ms = 7000) => { clearTimeout(toastTimer.current); setToast({ tone, text }); toastTimer.current = setTimeout(() => setToast(null), ms); };
  const [summary, setSummary] = useState(null);
  const [cspData, setCspData] = useState([]);
  const [typeData, setTypeData] = useState([]);
  const [socialSecurity, setSocialSecurity] = useState(null);
  const [passbookCommission, setPassbookCommission] = useState(null);
  const [ruralCommission, setRuralCommission] = useState(null);
  const [dfsCommission, setDfsCommission] = useState(null);
  const [tabCommission, setTabCommission] = useState(null);
  const [matmCommission, setMatmCommission] = useState(null);
  const [loanLeadCommission, setLoanLeadCommission] = useState(null);
  const [apyCommission, setApyCommission] = useState(null);
  const [sourceTypeData, setSourceTypeData] = useState([]);
  const [sourceTypeTotal, setSourceTypeTotal] = useState(0);
  const [exceptions, setExceptions] = useState([]);
  const [dataError, setDataError] = useState("");
  const [apiVersion, setApiVersion] = useState("");
  const [uploadSources, setUploadSources] = useState(null);
  const [historyPeriods, setHistoryPeriods] = useState([]);
  const [selectedHistory, setSelectedHistory] = useState("current");
  const [viewingHistory, setViewingHistory] = useState(false);
  const [historyCspType, setHistoryCspType] = useState([]);
  const [historyLoading, setHistoryLoading] = useState(false);
  const [historyNotice, setHistoryNotice] = useState("");
  const [auditData, setAuditData] = useState(null);
  const [running, setRunning] = useState(false);
  const [runSecs, setRunSecs] = useState(0);
  const autoRunStarted = useRef(false);
  const [sourceStatus, setSourceStatus] = useState(null);
  const [periodGrain, setPeriodGrain] = useState("day");
  const [periodData, setPeriodData] = useState([]);
  const [periodError, setPeriodError] = useState("");
  const [periodStart, setPeriodStart] = useState("");
  const [periodEnd, setPeriodEnd] = useState("");
  const [periodCsp, setPeriodCsp] = useState("");
  const [periodType, setPeriodType] = useState("");
  const [traceRows, setTraceRows] = useState([]);
  const [traceTotal, setTraceTotal] = useState(0);
  const [traceSearch, setTraceSearch] = useState("");
  const [traceOffset, setTraceOffset] = useState(0);
  const [harnessReport, setHarnessReport] = useState(null);
  const [harnessBusy, setHarnessBusy] = useState(false);
  const [harnessError, setHarnessError] = useState("");
  const [harnessToolResult, setHarnessToolResult] = useState(null);
  const [harnessToolBusy, setHarnessToolBusy] = useState("");
  const runHarnessTool = async (toolName) => { setHarnessToolBusy(toolName); setHarnessError(""); try { const r = await fetch(`${API_BASE}/api/ai-harness/tools/${toolName}`, {method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({})}); const d = await r.json(); if (!r.ok) throw new Error(d.detail || `Tool ${toolName} failed`); setHarnessToolResult(d); } catch(e) { setHarnessError(e.message || "Harness tool failed"); } finally { setHarnessToolBusy(""); } };
  const runHarness = async () => { setHarnessBusy(true); setHarnessError(""); try { const r = await fetch(`${API_BASE}/api/ai-harness/investigate`, {method:"POST"}); const d = await r.json(); if (!r.ok) throw new Error(d.detail || "Investigation unavailable"); setHarnessReport(d); } catch(e) { setHarnessError(e.message || "Investigation unavailable"); } finally { setHarnessBusy(false); } };

  const loadTrace = async (offset=0) => {
    try {
      const q = new URLSearchParams({offset:String(offset), limit:"100"});
      if (traceSearch) q.set("search", traceSearch);
      if (viewingHistory && selectedHistory !== "current") q.set("period_key", selectedHistory);
      const r = await fetch(`${API_BASE}/api/operational/transactions?${q.toString()}`);
      const d = await r.json();
      if (!r.ok) throw new Error(d.detail || "Transaction trace unavailable");
      setTraceRows(d.rows || []); setTraceTotal(d.total || 0); setTraceOffset(offset);
    } catch(e) { setTraceRows([]); setTraceTotal(0); setDataError(friendlyApiError(e, "load transaction trace")); }
  };

  useEffect(() => {
    if (!running) { setRunSecs(0); return undefined; }
    const started = Date.now();
    const t = setInterval(() => setRunSecs(Math.floor((Date.now() - started) / 1000)), 1000);
    return () => clearInterval(t);
  }, [running]);

  const runReconciliation = async (openAudit=false, quiet=false) => {
    setRunning(true);
    try {
      const r = await fetch(`${API_BASE}/api/reconciliation/run`, {method:"POST"});
      const d = await r.json();
      if (!r.ok) throw new Error(d.detail || "Reconciliation could not be completed.");
      await loadReconciliation();
      await loadSourceStatus(false);
      // The server saves the month (snapshot + its source files in the database) as part of the run.
      try {
        const hd = d.month_saved || {};
        if (hd.saved) {
          setViewingHistory(false); setSelectedHistory("current");
          if (hd.sources_saved_to_database === false) setHistoryNotice(`Reconciliation saved, but the month's source files could not be stored in the database: ${hd.sources_error || "unknown error"}`);
          const list = await fetch(`${API_BASE}/api/reconciliation/history`, {cache:"no-store"});
          if (list.ok) setHistoryPeriods((await list.json()).periods || []);
        } else {
          const message = hd.error || "Unknown error";
          setHistoryNotice(`Reconciliation succeeded, but monthly history was not saved: ${message}`);
          console.warn("Reconciliation succeeded, but monthly history snapshot was not saved:", message);
        }
      } catch (historyError) {
        setHistoryNotice(`Reconciliation succeeded, but monthly history could not be saved: ${historyError.message || "API unavailable"}`);
        console.warn("Monthly history snapshot could not be saved:", historyError);
      }
      if (openAudit) { setActive("Audit & Reports"); alert(`Reconciliation completed. Run ID: ${d.run_id}`); }
    } catch(e) { if (quiet) setDataError(friendlyApiError(e, "run reconciliation")); else alert(friendlyApiError(e, "run reconciliation")); }
    finally { setRunning(false); }
  };

  const loadHistoryList = async () => {
    let listed = [];
    try {
      const r = await fetch(`${API_BASE}/api/reconciliation/history`, {cache:"no-store"});
      const d = await r.json();
      if (r.ok) {
        const periods = Array.isArray(d.periods) ? d.periods : [];
        setHistoryPeriods(periods);
        listed = periods;
        if (!periods.length) setHistoryNotice("No previous reconciliation history is available on this installation yet. Past periods will appear after a successful reconciliation is archived; older runs can only be recovered if their audit log still exists.");
        else setHistoryNotice("");
      } else setHistoryNotice(d.detail || "Could not load monthly reconciliation history.");
    } catch (_) { /* History is additive; it must not break the current workflow. */ }
    return listed;
  };

  const restoreSavedMonth = async (periodKey) => {
    const item = historyPeriods.find(p => p.period_key === periodKey);
    if (!window.confirm(`Restore the saved source files of ${item?.period_label || periodKey} into the current workspace?

The current workspace files are replaced. Nothing needs to be uploaded again; run reconciliation afterwards to recalculate with the current SBI rules.`)) return;
    setHistoryLoading(true);
    try {
      const r = await fetch(`${API_BASE}/api/reconciliation/history/${encodeURIComponent(periodKey)}/restore`, {method:"POST"});
      const d = await r.json();
      if (!r.ok) throw new Error(d.detail || "The saved month could not be restored.");
      setViewingHistory(false); setSelectedHistory("current");
      await loadSourceStatus(false);
      setHistoryNotice(d.message || "Saved month restored.");
    } catch (e) { alert(friendlyApiError(e, "restore the saved month")); }
    finally { setHistoryLoading(false); }
  };

  const showHistoricalPeriod = async (periodKey) => {
    // A CSP/type picked for one month may not exist in another, which would leave an empty table.
    setCsp("All CSPs"); setType("All Transaction Types"); setStatus("All Status");
    if (periodKey === "current") {
      setSelectedHistory("current"); setViewingHistory(false);
      await loadReconciliation();
      return;
    }
    setHistoryLoading(true); setDataError("");
    try {
      const r = await fetch(`${API_BASE}/api/reconciliation/history/${encodeURIComponent(periodKey)}`, {cache:"no-store"});
      const d = await r.json();
      if (!r.ok) throw new Error(d.detail || "Saved reconciliation period could not be loaded.");
      const summaryData = d.summary || {};
      setSummary({...summaryData, supplemental: d.supplemental || {}, historical_snapshot:true, historical_period_label:d.period_label, historical_saved_at:d.saved_at});
      setUploadSources(summaryData.upload_sources || null); setHistoryCspType(d.csp_type || []);
      setCspData((d.csp || []).map(row => ({
        csp:String(row.csp_id ?? "Unknown"), name:String(row.csp_id ?? "Unknown CSP"),
        txns:row.successful_transactions ?? 0, amount:row.transaction_amount ?? 0, reportBase:row.report_base ?? 0,
        expected:row.verified_expected_commission ?? null, actual:row.actual_commission ?? null,
        variance:row.financial_gap ?? row.variance ?? null, countVariance:row.count_variance ?? null,
        status:Number(row.exception_groups||0)>0 ? "Exception" : (row.expected_commission==null ? "Rate Master Missing" : (Math.abs(Number(row.variance||0))<0.005 ? "Reconciled" : Number(row.variance||0)>0 ? "Shortfall" : "Excess"))
      })));
      setTypeData((d.transaction_types || []).map(row => ({
        type:String(row.transaction_type ?? "Unknown"), mappingConfidence:String(row.mapping_confidence ?? "—"), expectedStatus:String(row.expected_calculation_status ?? "—"),
        txns:row.successful_transactions ?? 0, amount:row.transaction_amount ?? 0,
        reportBase:row.bc_report_base_overlap ?? row.report_base ?? 0, reportBaseTotal:row.bc_report_base_total ?? null,
        reportCommission:row.bc_report_commission_overlap ?? row.actual_commission ?? null, reportCommissionTotal:row.bc_report_commission_total ?? null,
        bcOnlyBase:row.bc_only_base ?? null, bcOnlyCommission:row.bc_only_commission ?? null,
        expected:row.expected_commission ?? null, verifiedExpected:row.verified_expected_commission ?? null, actual:row.actual_commission ?? null,
        variance:row.financial_gap ?? row.variance ?? null, countVariance:row.count_variance ?? null
      })));
      setExceptions((d.exceptions || []).map((row,i)=>({
        id:row.exception_id ?? `EX-${String(i+1).padStart(4,"0")}`, csp:String(row.csp_id ?? "Unknown"), type:String(row.transaction_type ?? "Unknown"), ref:row.transaction_id ?? "AGGREGATED",
        expected:row.expected_commission ?? 0, actual:row.actual_commission ?? 0, reportBase:row.report_base ?? 0, txns:row.successful_transactions ?? 0,
        variance:row.variance ?? row.count_variance ?? 0, reason:row.reconciliation_status ?? "Exception", rootCause:row.root_cause ?? "Reconciliation exception",
        action:row.recommended_action ?? "Review the CSP + transaction-type exception and source records.", severity:row.severity ?? "Medium", status:row.status ?? "Open"
      })));
      const st = d.successful_transaction_types || {};
      setSourceTypeData((st.rows || []).map(row=>({type:String(row.transaction_type ?? "Unknown"),txns:Number(row.successful_transactions||0),amount:Number(row.transaction_amount||0),csps:Number(row.unique_csps||0)})));
      setSourceTypeTotal(Number(st.total_successful_transactions||0));
      const extra = d.supplemental || {};
      setSocialSecurity(extra.social_security || null); setPassbookCommission(extra.passbook_printing || null); setRuralCommission(extra.rural_commission || null);
      setDfsCommission(extra.dfs_commission || null); setTabCommission(extra.tab_commission || null); setMatmCommission(extra.matm_commission || null);
      // Restore every supplemental dashboard control from the selected saved period.
      // Omitting Loan Lead here left that panel showing stale/current-period data while
      // the rest of the dashboard was displaying a historical snapshot.
      setLoanLeadCommission(extra.loan_lead_commission || null);
      setApyCommission(extra.apy_commission || null);
      setSelectedHistory(periodKey); setViewingHistory(true); setDataError(""); setActive("Dashboard");
    } catch (e) { setDataError(e.message || "Could not load saved reconciliation."); }
    finally { setHistoryLoading(false); }
  };

  const loadAudit = async () => {
    setAuditData(null);
    try {
      const [a,b,h] = await Promise.all([
        fetch(`${API_BASE}/api/audit/latest`, {cache:"no-store"}),
        fetch(`${API_BASE}/api/audit/controls`, {cache:"no-store"}),
        fetch(`${API_BASE}/api/audit/runs?limit=20`, {cache:"no-store"})
      ]);
      const [da,db,dh] = await Promise.all([a.json().catch(()=>({})), b.json().catch(()=>({})), h.json().catch(()=>({}))]);
      if (!a.ok) {
        setAuditData({error: da.detail || "No completed reconciliation run is recorded yet."});
        return;
      }
      if (!b.ok) throw new Error(db.detail || "Audit control totals could not be loaded.");
      if (!h.ok) throw new Error(dh.detail || "Audit run history could not be loaded.");
      setAuditData({latest: da, controls: db, history: Array.isArray(dh?.runs) ? dh.runs : []});
    } catch(e) {
      setAuditData({error:e.message || "Audit & Reports could not be loaded."});
    }
  };

  const loadSourceStatus = async (autoRun=true) => {
    try {
      const r = await fetch(`${API_BASE}/api/reconciliation/status`, {cache:"no-store"});
      const d = await r.json();
      if (!r.ok) throw new Error(d.detail || 'Unable to read upload status.');
      setSourceStatus(d);
      setUploadSources(d.upload_sources || null);
      // Rural Commission is an independent monthly control. Load its status even
      // before the core transaction reconciliation has run, so the user can see
      // whether the period-specific Rural CSP evidence is missing or validated.
      try {
        const ruralResponse = await fetch(`${API_BASE}/api/reconciliation/rural-commission`, {cache:"no-store"});
        const ruralData = await ruralResponse.json();
        setRuralCommission(ruralResponse.ok ? (ruralData || null) : {available:false,status:'ERROR',message:ruralData?.detail || 'Rural Commission control could not load.',summary:{},rows:[]});
      } catch (ruralError) {
        setRuralCommission({available:false,status:'ERROR',message:ruralError?.message || 'Rural Commission control could not reach the backend.',summary:{},rows:[]});
      }
      try {
        const dfsResponse = await fetch(`${API_BASE}/api/upload/dfs-incentive/reconciliation`, {cache:"no-store"});
        const dfsData = await dfsResponse.json();
        setDfsCommission(dfsResponse.ok ? (dfsData || null) : {available:false,status:'ERROR',message:dfsData?.detail || 'DFS control could not load.',summary:{},rows:[]});
      } catch (dfsError) {
        setDfsCommission({available:false,status:'ERROR',message:dfsError?.message || 'DFS control could not reach the backend.',summary:{},rows:[]});
      }
      try {
        const tabResponse = await fetch(`${API_BASE}/api/upload/tab-incentive/reconciliation`, {cache:"no-store"});
        const tabData = await tabResponse.json();
        setTabCommission(tabResponse.ok ? (tabData || null) : {available:false,status:'ERROR',message:tabData?.detail || 'TAB incentive control could not load.',summary:{},rows:[]});
      } catch (tabError) {
        setTabCommission({available:false,status:'ERROR',message:tabError?.message || 'TAB incentive control could not reach the backend.',summary:{},rows:[]});
      }
      try {
        const matmResponse = await fetch(`${API_BASE}/api/upload/matm-incentive/reconciliation`, {cache:"no-store"});
        const matmData = await matmResponse.json();
        setMatmCommission(matmResponse.ok ? (matmData || null) : {available:false,status:'ERROR',message:matmData?.detail || 'm-ATM control could not load.',summary:{},rows:[]});
      } catch (matmError) {
        setMatmCommission({available:false,status:'ERROR',message:matmError?.message || 'm-ATM control could not reach the backend.',summary:{},rows:[]});
      }
      try {
        const loanResponse = await fetch(`${API_BASE}/api/upload/loan-lead-generation/reconciliation`, {cache:"no-store"});
        const loanData = await loanResponse.json();
        setLoanLeadCommission(loanResponse.ok ? (loanData || null) : {available:false,status:'ERROR',message:loanData?.detail || 'Loan Lead control could not load.',summary:{},rows:[]});
      } catch (loanError) {
        setLoanLeadCommission({available:false,status:'ERROR',message:loanError?.message || 'Loan Lead control could not reach the backend.',summary:{},rows:[]});
      }
      if (d.reconciliation_cached) {
        await loadReconciliation();
      } else {
        // Never retain core results from a previous upload batch, but retain the
        // independent Rural control status fetched above.
        setSummary(null); setCspData([]); setTypeData([]); setSocialSecurity(null); setPassbookCommission(null); setSourceTypeData([]); setSourceTypeTotal(0); setExceptions([]);
        setDataError(d.ready_to_run ? "Sources are validated. Run reconciliation to calculate the current period." : "No completed transaction reconciliation. Upload and validate the current period's required files.");
        // Reconciliation is deliberately explicit. Upload/validation never triggers a financial run.
      }
      return d;
    } catch (e) { setSourceStatus(null); setUploadSources(null); setSummary(null); setCspData([]); setTypeData([]); setSocialSecurity(null); setPassbookCommission(null); setRuralCommission(null); setSourceTypeData([]); setSourceTypeTotal(0); setExceptions([]); setDataError(e.message || "No current reconciliation data."); }
  };

  const loadReconciliation = async () => {
    try {
      setDataError("");
      // Load PMJJBY/PMSBY independently: its CSP-wise monthly source + BC report
      // control must remain visible even if the general Success/rate-master workflow
      // is incomplete or has a separate validation error.
      try {
        const ssResponse = await fetch(`${API_BASE}/api/reconciliation/social-security`, {cache:"no-store"});
        const ssData = await ssResponse.json();
        setSocialSecurity(ssResponse.ok ? (ssData || null) : {available:false,status:'ERROR',message:ssData?.detail || 'PMJJBY/PMSBY control could not load.',schemes:[],rows:[],total:{}});
      } catch (ssError) {
        setSocialSecurity({available:false,status:'ERROR',message:ssError?.message || 'PMJJBY/PMSBY control could not reach the backend.',schemes:[],rows:[],total:{}});
      }
      const urls = [
        `${API_BASE}/api/dashboard/summary`,
        `${API_BASE}/api/reconciliation/csp`,
        `${API_BASE}/api/reconciliation/transaction-type`,
        `${API_BASE}/api/reconciliation/exceptions`,
        `${API_BASE}/api/reconciliation/rural-commission`,
        `${API_BASE}/api/reconciliation/passbook-printing`,
        `${API_BASE}/api/upload/dfs-incentive/reconciliation`,
        `${API_BASE}/api/upload/tab-incentive/reconciliation`,
        `${API_BASE}/api/upload/matm-incentive/reconciliation`
      ];
      const responses = await Promise.all(urls.map(u => fetch(u, {cache:"no-store"})));
      const data = await Promise.all(responses.map(r => r.json()));
      const failed = responses.findIndex(r => !r.ok);
      if (failed >= 0) throw new Error(data[failed]?.detail || "Upload both source files first.");
      setSummary(data[0]);
      setRuralCommission(data[4] || null);
      setPassbookCommission(data[5] || null);
      setDfsCommission(data[6] || null);
      setTabCommission(data[7] || null);
      setMatmCommission(data[8] || null);
      setUploadSources(data[0]?.upload_sources || null);
      try { const vr = await fetch(`${API_BASE}/api/version`, {cache:"no-store"}); if (vr.ok) { const vd = await vr.json(); setApiVersion(vd.version || ""); } } catch {}
      setCspData(data[1].map(r => ({
        csp: String(r.csp_id ?? "Unknown"), name: String(r.csp_id ?? "Unknown CSP"),
        txns: r.successful_transactions ?? 0, amount: r.transaction_amount ?? 0, reportBase: r.report_base ?? 0,
        expected: r.verified_expected_commission ?? null, actual: r.actual_commission ?? null, variance: r.financial_gap ?? r.variance ?? null, countVariance: r.count_variance ?? null,
        status: Number(r.exception_groups||0)>0 ? "Exception" : (r.expected_commission==null ? "Rate Master Missing" : (Math.abs(Number(r.variance||0))<0.005 ? "Reconciled" : Number(r.variance||0)>0 ? "Shortfall" : "Excess"))
      })));
      setTypeData(data[2].map(r => ({
        type: String(r.transaction_type ?? "Unknown"),
        mappingConfidence: String(r.mapping_confidence ?? "—"),
        expectedStatus: String(r.expected_calculation_status ?? "—"),
        txns: r.successful_transactions ?? 0,
        amount: r.transaction_amount ?? 0,
        // Count comparison uses only the overlapping CSP + transaction-type BC
        // population. Full BC-source totals remain separate controls in the API.
        reportBase: r.bc_report_base_overlap ?? r.report_base ?? 0,
        reportBaseTotal: r.bc_report_base_total ?? null,
        reportCommission: r.bc_report_commission_overlap ?? r.actual_commission ?? null,
        reportCommissionTotal: r.bc_report_commission_total ?? null,
        bcOnlyBase: r.bc_only_base ?? null,
        bcOnlyCommission: r.bc_only_commission ?? null,
        expected: r.expected_commission ?? null,
        verifiedExpected: r.verified_expected_commission ?? null,
        actual: r.actual_commission ?? null,
        // Passbook CSP-wise source lacks account IDs, so the approved-rate estimate
        // is provisional (the 5-print/account/month cap cannot be verified).
        // Still show the calculation and variance instead of the misleading "See Passbook control".
        variance: String(r.transaction_type ?? '').trim().toUpperCase() === 'PASSBOOK PRINTING'
          ? ((r.actual_commission != null && r.expected_commission != null)
              ? Number(r.actual_commission) - Number(r.expected_commission) : null)
          : (r.financial_gap ?? r.variance ?? null),
        countVariance: r.count_variance ?? null
      })));
      // Source-of-truth transaction-type counts come directly from the uploaded
      // Successful Transaction Sheet. They are deliberately independent of BC
      // joins/rate rules so reconciliation logic can never hide source rows.
      try {
        const sr = await fetch(`${API_BASE}/api/dashboard/successful-transaction-types`, {cache:"no-store"});
        if (sr.ok) {
          const sd = await sr.json();
          setSourceTypeData((sd.rows || []).map(r => ({
            type: String(r.transaction_type ?? "Unknown"),
            txns: Number(r.successful_transactions || 0),
            amount: Number(r.transaction_amount || 0),
            csps: Number(r.unique_csps || 0)
          })));
          setSourceTypeTotal(Number(sd.total_successful_transactions || 0));
        }
      } catch {}
      setExceptions(data[3].map((r, i) => ({
        id: r.exception_id ?? `EX-${String(i + 1).padStart(4, "0")}`,
        csp: String(r.csp_id ?? "Unknown"), type: String(r.transaction_type ?? "Unknown"), ref: r.transaction_id ?? "AGGREGATED",
        expected: r.expected_commission ?? 0, actual: r.actual_commission ?? 0, reportBase: r.report_base ?? 0, txns: r.successful_transactions ?? 0, variance: r.variance ?? r.count_variance ?? 0,
        reason: r.reconciliation_status ?? "Exception", rootCause: r.root_cause ?? "Reconciliation exception", action: r.recommended_action ?? "Review the CSP + transaction-type exception and source records.", severity: r.severity ?? "Medium", status: r.status ?? "Open"
      })));
    } catch (e) {
      setSummary(null); setUploadSources(null); setCspData([]); setTypeData([]); setSocialSecurity(null); setPassbookCommission(null); setRuralCommission(null); setSourceTypeData([]); setSourceTypeTotal(0); setExceptions([]); setDataError(friendlyApiError(e, "load dashboard data"));
    }
  };

  useEffect(() => {
    // A page load/refresh never deletes anything: the current month's uploads and results are kept on the server,
    // so a reload (or a second browser tab) cannot wipe a colleague's work. Use "Clear workspace" for that.
    // After a restart the workspace starts empty and NO saved month is opened by itself: a saved month (Aug, Sep,
    // Oct...) opens only when the user picks it from "Reconciled month".
    void loadHistoryList();
    void loadSourceStatus(false);
  }, []);

  const canClearWorkspace = ["org_admin", "super_admin"].includes(String(user?.role || ""));
  const clearWorkspace = async () => {
    setOperationsMenuOpen(false);
    if (!window.confirm("Clear the current workspace?\n\nThe uploaded files and results of the current period are deleted from the server. Saved (historical) months and the approved rule masters are kept. This cannot be undone.")) return;
    try {
      const r = await fetch(`${API_BASE}/api/workspace/clear-current-data`, {method:"POST", cache:"no-store"});
      const d = await r.json().catch(() => ({}));
      if (!r.ok) throw new Error(d.detail || "Could not clear the workspace.");
      setSummary(null); setCspData([]); setTypeData([]); setSocialSecurity(null); setPassbookCommission(null); setRuralCommission(null); setDfsCommission(null); setTabCommission(null); setMatmCommission(null);
      setLoanLeadCommission(null); setApyCommission(null); setSourceTypeData([]); setSourceTypeTotal(0); setExceptions([]);
      setPeriodData([]); setTraceRows([]); setTraceTotal(0); setAuditData(null);
      setHarnessReport(null); setHarnessToolResult(null); setUploadSources(null);
      setViewingHistory(false); setSelectedHistory("current");
      setDataError("");
      await loadSourceStatus(false);
    } catch (e) { setDataError(friendlyApiError(e, "clear the workspace")); }
  };
  useEffect(() => { if (active === "Audit & Reports") loadAudit(); if (active === "Transaction Traceability") loadTrace(0); }, [active, viewingHistory, selectedHistory]);
  useEffect(() => {
    if (active !== "Period Analysis") return;
    (async()=>{
      try {
        setPeriodError("");
        const q=new URLSearchParams({grain:periodGrain});
        if(periodStart) q.set("start_date",periodStart);
        if(periodEnd) q.set("end_date",periodEnd);
        if(periodCsp) q.set("csp_id",periodCsp);
        if(periodType) q.set("transaction_type",periodType);
        if(viewingHistory && selectedHistory!=="current") q.set("period_key",selectedHistory);
        const r=await fetch(`${API_BASE}/api/reconciliation/time?${q.toString()}`);
        const d=await r.json();
        if(!r.ok) throw new Error(d.detail||"Period analysis unavailable");
        setPeriodData(d);
      } catch(e){ setPeriodData([]); setPeriodError(e.message||"Period analysis unavailable"); }
    })();
  }, [active, periodGrain, periodStart, periodEnd, periodCsp, periodType, viewingHistory, selectedHistory]);

  useEffect(() => {
    // The default date range belongs to the current upload; a saved month uses its own dates, so start empty.
    if(viewingHistory) { setPeriodStart(""); setPeriodEnd(""); return; }
    const t=uploadSources?.transactions;
    if(t?.period_start && !periodStart) setPeriodStart(t.period_start);
    if(t?.period_end && !periodEnd) setPeriodEnd(t.period_end);
  }, [uploadSources, viewingHistory, selectedHistory]);

  const filteredCsp = useMemo(() => cspData.filter(r =>
    (csp === "All CSPs" || r.csp === csp) && (search === "" || `${r.csp} ${r.name}`.toLowerCase().includes(search.toLowerCase()))
  ), [cspData, csp, search]);
  const filteredExceptions = useMemo(() => exceptions.filter(e =>
    (csp === "All CSPs" || e.csp === csp) && (type === "All Transaction Types" || e.type === type) &&
    (status === "All Status" || e.status === status) && (search === "" || `${e.id} ${e.csp} ${e.type} ${e.ref}`.toLowerCase().includes(search.toLowerCase()))
  ), [exceptions, csp, type, status, search]);

  const refresh = async () => {
    if (refreshing) return;
    setRefreshing(true);
    setDataError("");
    try {
      // Refresh means re-read the live backend state, not merely repaint React.
      // Disable browser HTTP caching so a changed upload/reconciliation cannot
      // leave the dashboard showing an earlier API response.
      if (viewingHistory && selectedHistory !== "current") {
        // Viewing a saved month: re-read that month, never overwrite it with the current workspace's data.
        const keepTab = active;
        await showHistoricalPeriod(selectedHistory);
        setActive(keepTab);
      } else {
        await loadSourceStatus(false);
      }
      if (active === "Audit & Reports") await loadAudit();
      if (active === "Transaction Traceability") await loadTrace(0);
      if (active === "AI Harness") {
        setHarnessReport(null);
        setHarnessToolResult(null);
        setHarnessError("");
      }
      if (active === "Period Analysis") {
        // Changing the grain to itself does not trigger its effect; fetch the
        // currently selected period explicitly on refresh.
        const q = new URLSearchParams({grain:periodGrain});
        if (periodStart) q.set("start_date",periodStart);
        if (periodEnd) q.set("end_date",periodEnd);
        if (periodCsp) q.set("csp_id",periodCsp);
        if (periodType) q.set("transaction_type",periodType);
        if (viewingHistory && selectedHistory !== "current") q.set("period_key", selectedHistory);
        const r = await fetch(`${API_BASE}/api/reconciliation/time?${q.toString()}`, {cache:"no-store"});
        const d = await r.json();
        if (!r.ok) throw new Error(d.detail || "Period analysis refresh failed.");
        setPeriodData(d);
        setPeriodError("");
      }
    } catch (e) {
      setDataError(friendlyApiError(e, "refresh dashboard data"));
    } finally {
      setRefreshing(false);
    }
  };
  // The month on screen decides what is exported: a saved month is built from its stored snapshot, the current
  // workspace from its uploaded files. Building the workbook takes several seconds, so progress and the result are shown.
  const exportReport = async () => {
    if (exporting) return;
    const savedMonth = viewingHistory && selectedHistory && selectedHistory !== "current";
    if (!savedMonth && !summary) { showToast("warn", "Nothing to export yet: upload the files and run the reconciliation, or pick a reconciled month at the top."); return; }
    setExporting(true);
    showToast("info", "Preparing the Excel report… this can take up to a minute.", 120000);
    try {
      const url = savedMonth ? `${API_BASE}/api/reconciliation/history/${encodeURIComponent(selectedHistory)}/export` : `${API_BASE}/api/reconciliation/export?format=xlsx`;
      const { name, size } = await downloadFile(url, savedMonth ? `revenue_reconciliation_${selectedHistory}.xlsx` : "revenue_reconciliation_audit_report.xlsx");
      showToast("good", `Downloaded ${name} (${(size / 1048576).toFixed(1)} MB). Check your browser's downloads.`);
    } catch (e) { showToast("warn", friendlyApiError(e, "export the report"), 15000); }
    finally { setExporting(false); }
  };

  // The PDF report is built from the completed month (a saved month, or the current workspace's month once it has been reconciled).
  const exportPdf = async () => {
    if (pdfBusy) return;
    const savedMonth = viewingHistory && selectedHistory && selectedHistory !== "current";
    if (!savedMonth && !summary) { showToast("warn", "Nothing to report yet: upload the files and run the reconciliation, or pick a reconciled month at the top."); return; }
    setPdfBusy(true);
    showToast("info", "Preparing the PDF report… this takes about 10 seconds.", 60000);
    try {
      const key = savedMonth ? selectedHistory : "current";
      const { name, size } = await downloadFile(`${API_BASE}/api/reconciliation/history/${encodeURIComponent(key)}/report`, `Revenue_Reconciliation_Report_${savedMonth ? selectedHistory : "current"}.pdf`);
      showToast("good", `Downloaded ${name} (${Math.max(1, Math.round(size / 1024))} KB). Check your browser's downloads.`);
    } catch (e) { showToast("warn", friendlyApiError(e, "create the PDF report"), 15000); }
    finally { setPdfBusy(false); }
  };

  const pieData = summary ? [{name:"Matched",value:Number(summary.count_matched_groups||0)},{name:"Exceptions",value:Math.max(0,Number(summary.count_control_groups||0)-Number(summary.count_matched_groups||0))}] : [];
  // Monthly incentive rows are shown in the type table but are not in typeData, so list them here too.
  const MONTHLY_TYPE_OPTIONS = ['Rural Commission','DFS Incentive','Women CSP Incentive','Loan Lead Generation','TAB Incentive','Passbook Printer Cost Reimbursement','m-ATM Cash Incentive'];
  const typeOptions = [...new Set([...typeData.map(x => x.type), ...MONTHLY_TYPE_OPTIONS])].sort((a,b)=>String(a).localeCompare(String(b)));
  const cspOptions = [...new Set(cspData.map(x => x.csp))].sort((a,b)=>String(a).localeCompare(String(b),undefined,{numeric:true}));
  // Filters live only on the detail pages, and each page shows only the filters that really change it.
  // The Dashboard is a full-month overview and has no filters.
  const PAGE_FILTERS = {'CSP Analysis':['csp'], 'Transaction Analysis':['type'], 'Exception Center':['csp','type','status']};
  const FILTER_PAGES = Object.keys(PAGE_FILTERS);
  const pageFields = PAGE_FILTERS[active] || [];
  const activeFilterCount = (pageFields.includes('csp') && csp !== "All CSPs") + (pageFields.includes('type') && type !== "All Transaction Types") + (pageFields.includes('status') && status !== "All Status");
  const resetFilters = () => { setCsp("All CSPs"); setType("All Transaction Types"); setStatus("All Status"); };

  const periodLabel = (() => {
    const t = uploadSources?.transactions;
    if (!t) return "No active reconciliation period";
    if (t.period_start && t.period_end) return t.period_start === t.period_end ? t.period_start : `${t.period_start} → ${t.period_end}`;
    return t.filename || "Current upload";
  })();

  // Background auto-run: once the two required files are validated and nothing changes for AUTO_RUN_DELAY_MS,
  // the reconciliation starts by itself. It runs once per distinct set of uploaded sources (a failed run is not retried
  // in a loop), never while a saved month is being viewed, and can be cancelled from the banner.
  const AUTO_RUN_DELAY_MS = 15000;
  const autoRunFor = useRef("");
  const autoRunTimer = useRef(null);
  const [autoRunNote, setAutoRunNote] = useState("");
  const sourceSignature = useMemo(() => JSON.stringify(sourceStatus?.upload_sources || null), [sourceStatus]);
  useEffect(() => {
    clearTimeout(autoRunTimer.current);
    const eligible = sourceStatus?.ready_to_run && !sourceStatus?.reconciliation_cached && !viewingHistory && autoRunFor.current !== sourceSignature;
    if (running) { setAutoRunNote("Reconciliation is running in the background. You can keep working; results appear here when it finishes."); return; }
    if (!eligible) { setAutoRunNote(""); return; }
    setAutoRunNote(`Required files are ready. Reconciliation will start by itself in ${AUTO_RUN_DELAY_MS / 1000} seconds. Add any supporting files first if you have them.`);
    autoRunTimer.current = setTimeout(() => { autoRunFor.current = sourceSignature; void runReconciliation(false, true); }, AUTO_RUN_DELAY_MS);
    return () => clearTimeout(autoRunTimer.current);
  }, [sourceStatus, running, viewingHistory, sourceSignature]);
  const cancelAutoRun = () => { clearTimeout(autoRunTimer.current); autoRunFor.current = sourceSignature; setAutoRunNote(""); };
  const runNowFromBanner = () => { clearTimeout(autoRunTimer.current); autoRunFor.current = sourceSignature; void runReconciliation(false, true); };

  const paletteItems = [
    ...[['Dashboard',LayoutDashboard],['Data Upload',Upload],['Reconciliation',FileCheck2],['AI Harness',Bot],['Transaction Analysis',BarChart3],['CSP Analysis',Users],['CSP Transaction Counts',Table2],['Repeat & Unexplained',ListChecks],['Exception Center',AlertTriangle]].map(([label,icon])=>({id:label,label,icon,group:'Control center',kind:'page'})),
    ...[['Successful Transactions',Database],['BC Commission Data',CircleDollarSign],['SBI Expected Commission Rule',FileText],['Data Processing',Zap],['Period Analysis',TrendingUp],['Transaction Traceability',SearchCheck],['Audit & Reports',ShieldCheck]].map(([label,icon])=>({id:label,label,icon,group:'Operations',kind:'page'})),
    {id:'act-refresh',label:'Refresh current workspace',icon:RefreshCw,group:'Action',kind:'refresh'},
    {id:'act-export',label:'Download reconciliation audit workbook',icon:Download,group:'Action',kind:'export'},
    {id:'act-signout',label:'Sign out',icon:X,group:'Action',kind:'signout'},
  ];
  const onPalettePick = (it) => {
    if (it.kind === 'page') { setActive(it.id); setNavOpen(false); }
    else if (it.kind === 'refresh') refresh();
    else if (it.kind === 'export') exportReport();
    else if (it.kind === 'signout') signOut();
  };

  return <div className="enterprise-app">
    <header className="enterprise-topbar">
      <NavToggle open={navOpen} onClick={()=>setNavOpen(v=>!v)}/>
      <div className="enterprise-brand">
        <div className="enterprise-logo"><img src={`${import.meta.env.BASE_URL}eko-logo.png`} alt="Eko"/></div>
        <div><div className="enterprise-title">Revenue Reconciliation</div><div className="enterprise-subtitle">EKO × SBI · BC Commission Control Center</div></div>
      </div>
      <div className="enterprise-top-actions">
        <SearchTrigger onClick={()=>setPaletteOpen(true)}/>
        <TextSizeControl ui={ui}/>
        <ThemeControl theme={theme}/>
        <div className="period-chip"><span className="live-dot"/> {periodLabel}</div>
        <button className="top-icon" title="Refresh current workspace" aria-label="Refresh current workspace" onClick={refresh} disabled={refreshing}><RefreshCw size={16} className={refreshing?"spin":""}/></button>
        <button className="top-icon" title={exporting?"Preparing the Excel report…":"Download reconciliation audit workbook"} aria-label="Download reconciliation audit workbook" aria-busy={exporting} onClick={exportReport} disabled={exporting}>{exporting?<RefreshCw size={16} className="spin"/>:<Download size={16}/>}</button>
        <div className="operations-menu-wrap">
          <button className="user-chip" aria-haspopup="menu" aria-expanded={operationsMenuOpen} onClick={()=>setOperationsMenuOpen(v=>!v)}>
            <div className="user-avatar">{(user?.email||"?").slice(0,2).toUpperCase()}</div><div><strong>{user?.email||"Signed in"}</strong><span>{String(user?.role||"").replace("_"," ")}</span></div><ChevronDown size={14}/>
          </button>
          {operationsMenuOpen && <div className="operations-menu" role="menu">
            <div className="operations-menu-heading">Workspace</div>
            {[['Dashboard','Dashboard'],['Upload current-period files','Data Upload'],['Reconciliation controls','Reconciliation'],['Audit & Reports','Audit & Reports']].map(([label,target])=><button key={target} role="menuitem" onClick={()=>{setActive(target);setOperationsMenuOpen(false);}}>{label}</button>)}
            <div className="operations-menu-status"><span className={`menu-status-dot ${sourceStatus?.ready_to_run?'ready':''}`}/>{sourceStatus?.ready_to_run?'Sources validated':sourceStatus?.reconciliation_cached?'Latest results available':'Current period not ready'}</div>
            {canClearWorkspace && <button role="menuitem" onClick={clearWorkspace}>Clear workspace</button>}
            <button role="menuitem" onClick={()=>{setOperationsMenuOpen(false);setPasswordOpen(true);}}>{canClearWorkspace?"Change / reset password":"Change password"}</button>
            <button role="menuitem" className="operations-menu-signout" onClick={()=>{setOperationsMenuOpen(false);signOut();}}>Sign out</button>
          </div>}
          {passwordOpen && <PasswordDialog apiBase={API_BASE} user={user} onClose={()=>setPasswordOpen(false)} onPasswordChanged={signOut}/>}
        </div>
      </div>
    </header>
    <div className="enterprise-shell">
      <div className={`ux-scrim ${navOpen?"open":""}`} onClick={()=>setNavOpen(false)}/>
      <aside className={`enterprise-sidebar ${navOpen?"open":""}`}>
        <div className="side-section-title">CONTROL CENTER</div>
        {[['Dashboard',LayoutDashboard],['Data Upload',Upload],['Reconciliation',FileCheck2],['AI Harness',Bot],['Transaction Analysis',BarChart3],['CSP Analysis',Users],['CSP Transaction Counts',Table2],['Repeat & Unexplained',ListChecks],['Exception Center',AlertTriangle]].map(([label,Icon])=><button key={label} onClick={()=>{setActive(label);setNavOpen(false)}} className={`enterprise-nav ${active===label?'active':''}`}><Icon size={17}/><span>{label}</span></button>)}
        <div className="side-section-title secondary">OPERATIONS</div>
        {[['Successful Transactions',Database],['BC Commission Data',CircleDollarSign],['SBI Expected Commission Rule',FileText],['Data Processing',Zap],['Period Analysis',TrendingUp],['Transaction Traceability',SearchCheck],['Audit & Reports',ShieldCheck]].map(([label,Icon])=><button key={label} onClick={()=>{setActive(label);setNavOpen(false)}} className={`enterprise-nav ${active===label?'active':''}`}><Icon size={17}/><span>{label}</span></button>)}
        <div className="side-bottom">
          <div className="agent-status-card"><div className="agent-status-icon"><Bot size={17}/></div><div><strong>AI Analysis Layer</strong><span><i/> Online · Explainable</span></div></div>
          <div className="security-note"><ShieldCheck size={14}/><span>Deterministic financial rules · Audit trace enabled</span></div>
        </div>
      </aside>
      <main className="enterprise-main">
        <div className="enterprise-head">
          <div><div className="enterprise-eyebrow">EKO · SBI BUSINESS CORRESPONDENT</div><h1>{active === 'Reconciliation' ? 'Reconciliation Command Center' : active}</h1><p>{active === 'Reconciliation' ? 'A management-ready view of transaction coverage, commission variance and exceptions.' : 'Manage and investigate the current reconciliation workspace.'}</p></div>
          <div className="head-actions">
            <label className="history-selector-label" title="Open a previously reconciled month"><span>Reconciled month</span><select value={selectedHistory} disabled={historyLoading} onChange={e=>void showHistoricalPeriod(e.target.value)}><option value="current">Current workspace</option>{historyPeriods.map(item=><option key={item.period_key} value={item.period_key}>{item.period_label}{item.legacy_audit_summary_only ? " · audit summary only" : ""}{item.saved_at ? ` · saved ${String(item.saved_at).slice(0,10)}` : ""}</option>)}</select></label>
            {viewingHistory && historyPeriods.find(p=>p.period_key===selectedHistory)?.restorable && <button className="enterprise-btn secondary" disabled={historyLoading} title="Bring this month's saved source files back into the workspace (no re-upload)" onClick={()=>void restoreSavedMonth(selectedHistory)}><RefreshCw size={15}/> Restore month files</button>}
            {FILTER_PAGES.includes(active) && <button className="enterprise-btn secondary" aria-expanded={showFilters} onClick={()=>setShowFilters(!showFilters)}><SlidersHorizontal size={15}/> Filters{activeFilterCount>0 ? ` (${activeFilterCount})` : ''}</button>}
            <button className="enterprise-btn secondary" onClick={()=>{setViewingHistory(false);setSelectedHistory("current");setActive('Data Upload')}}><Upload size={15}/> Upload</button>
            <button className="enterprise-btn primary" onClick={()=>runReconciliation(false)} disabled={running || !sourceStatus?.ready_to_run}>{running?<><RefreshCw size={15} className="spin"/> Running {runSecs}s</>:<><Zap size={15}/> Run Reconciliation</>}</button>
          </div>
        </div>
        {running && !autoRunNote && <div className="ux-runprog" role="status" aria-live="polite"><RefreshCw size={15} className="spin"/><span><strong>Reconciliation is running ({runSecs}s)</strong> A full month usually takes about 30 to 60 seconds. You can keep working; results appear here when it finishes.</span><i className="ux-runbar" aria-hidden="true"/></div>}
        {autoRunNote && <div className="ux-autorun" role="status" aria-live="polite">{running?<RefreshCw size={15} className="spin"/>:<Clock3 size={15}/>}<span>{autoRunNote}</span>{!running&&<><button type="button" className="enterprise-btn primary small" onClick={runNowFromBanner}>Run now</button><button type="button" className="enterprise-btn secondary small" onClick={cancelAutoRun}>Cancel auto-run</button></>}</div>}
        {historyNotice && !viewingHistory && <div className="history-view-banner"><div><strong>Monthly history status</strong><span>{historyNotice}</span></div><button className="enterprise-btn secondary" onClick={()=>void loadHistoryList()}>Refresh history</button></div>}
        {viewingHistory && <div className="history-view-banner"><div><strong>Viewing saved reconciliation: {summary?.historical_period_label || selectedHistory}</strong><span>{summary?.historical_note ? summary.historical_note + " To restore full CSP-wise, transaction-type and exception details, upload that month's original source files in the current workspace and rerun reconciliation; the new full snapshot will replace this summary-only entry. · " : "Full read-only historical snapshot · "}saved {summary?.historical_saved_at ? new Date(summary.historical_saved_at).toLocaleString() : "previously"}. Current uploads and current-period calculations are unchanged.</span></div><button className="enterprise-btn secondary" onClick={()=>void showHistoricalPeriod("current")}>Return to current workspace</button></div>}
        <div className={`enterprise-filter ${showFilters && FILTER_PAGES.includes(active)?'open':''}`} style={{gridTemplateColumns:`repeat(${pageFields.length+2}, minmax(0,1fr))`}}><div><label>Period</label><div className="filter-static">{periodLabel}</div></div>{pageFields.includes('csp') && <div><label>CSP</label><select value={csp} onChange={e=>setCsp(e.target.value)}><option>All CSPs</option>{cspOptions.map(x=><option key={x}>{x}</option>)}</select></div>}{pageFields.includes('type') && <div><label>Transaction Type</label><select value={type} onChange={e=>setType(e.target.value)}><option>All Transaction Types</option>{typeOptions.map(x=><option key={x}>{x}</option>)}</select></div>}{pageFields.includes('status') && <div><label>Status</label><select value={status} onChange={e=>setStatus(e.target.value)}><option>All Status</option><option>Open</option><option>Investigating</option><option>Resolved</option></select></div>}<div className="filter-reset-cell"><label>&nbsp;</label><button type="button" className="enterprise-btn secondary" disabled={activeFilterCount===0} onClick={resetFilters}>Reset filters</button></div></div>
        {FILTER_PAGES.includes(active) && activeFilterCount>0 && <div className="history-view-banner" role="status"><div><strong>Filter laga hai: {[pageFields.includes('csp')&&csp!=="All CSPs"&&`CSP ${csp}`, pageFields.includes('type')&&type!=="All Transaction Types"&&`Type ${type}`, pageFields.includes('status')&&status!=="All Status"&&`Status ${status}`].filter(Boolean).join(' · ')}</strong><span>Dikh rahe hain: {active==='CSP Analysis' ? `${filteredCsp.length} / ${cspData.length} CSP` : active==='Transaction Analysis' ? `${typeData.filter(r=>type==="All Transaction Types"||r.type===type).length} / ${typeData.length} transaction types` : `${filteredExceptions.length} / ${exceptions.length} exceptions`}.</span></div><button className="enterprise-btn secondary" onClick={resetFilters}>Reset filters</button></div>}
        <React.Suspense fallback={<div className="rr-loading" role="status">Loading…</div>}>{active === 'Data Upload' ? <UploadWorkspace onUploaded={()=>{setViewingHistory(false);setSelectedHistory("current");autoRunStarted.current=false; setSummary(null); setCspData([]); setTypeData([]); setSocialSecurity(null); setPassbookCommission(null); setRuralCommission(null); setSourceTypeData([]); setSourceTypeTotal(0); setExceptions([]); setDataError('Waiting for current upload reconciliation...'); void loadSourceStatus(false)}} sourceStatus={sourceStatus} onRunRequested={()=>runReconciliation(false)} /> : active === 'Successful Transactions' ? <SourceDataView kind="transactions" title="Successful Transaction Sheet" subtitle={viewingHistory?"Complete row-level data of the selected saved month, read from its stored upload.":"Complete row-level data fetched directly from the currently uploaded Successful Transaction source."} icon={Database} periodKey={viewingHistory?selectedHistory:null} periodLabel={viewingHistory?(summary?.historical_period_label||""):""}/> : active === 'BC Commission Data' ? <SourceDataView kind="commission" title="BC Commission Sheet" subtitle={viewingHistory?"Complete row-level data of the selected saved month, read from its stored upload.":"Complete row-level data fetched directly from the currently uploaded BC / Commission source."} icon={CircleDollarSign} periodKey={viewingHistory?selectedHistory:null} periodLabel={viewingHistory?(summary?.historical_period_label||""):""}/> : active === 'SBI Expected Commission Rule' ? <SourceDataView kind="expected_commission_rule" title="SBI Expected Commission Rule" subtitle="Permanent SBI commission master. Use the workbook-sheet selector to view both Consolidated Commission Master and Slabs & Incentive Matrices, including DFS targets, monthly incentives, and average-balance matrix." icon={FileText}/> : active === 'Data Processing' ? <ProcessingView periodKey={viewingHistory?selectedHistory:null}/> : active === 'Period Analysis' ? <PeriodAnalysisView grain={periodGrain} setGrain={setPeriodGrain} data={periodData} error={periodError} start={periodStart} setStart={setPeriodStart} end={periodEnd} setEnd={setPeriodEnd} csp={periodCsp} setCsp={setPeriodCsp} type={periodType} setType={setPeriodType}/> : active === 'Audit & Reports' ? <><SecurityChecklist apiBase={API_BASE}/><AuditView auditData={auditData} onRefresh={loadAudit} onRun={runReconciliation}/></> : active === 'Transaction Traceability' ? <TransactionTraceView rows={traceRows} total={traceTotal} offset={traceOffset} search={traceSearch} setSearch={setTraceSearch} onSearch={()=>loadTrace(0)} onPage={loadTrace}/> : active === 'Exception Center' ? <ExceptionCenterView exceptions={filteredExceptions} onExport={exportReport} search={search} setSearch={setSearch} periodKey={viewingHistory?selectedHistory:null}/> : active === 'AI Harness' ? <AIHarnessView report={harnessReport} busy={harnessBusy} error={harnessError} onRun={runHarness} onRunTool={runHarnessTool} toolResult={harnessToolResult} toolBusy={harnessToolBusy}/> : active === 'Repeat & Unexplained' ? <UnexplainedView key={selectedHistory} periodKey={viewingHistory&&selectedHistory!=="current"?selectedHistory:null} monthLabel={viewingHistory?(summary?.historical_period_label||selectedHistory):''} onToast={showToast}/> : active === 'CSP Transaction Counts' ? <CspTypeCountsView key={selectedHistory} snapshotRows={viewingHistory?historyCspType:null} monthLabel={viewingHistory?(summary?.historical_period_label||''):''}/> : active === 'CSP Analysis' ? <CspAnalysisView rows={filteredCsp} search={search} setSearch={setSearch} onExport={exportReport}/> : active === 'Transaction Analysis' ? <TransactionAnalysisView rows={type==="All Transaction Types" ? typeData : typeData.filter(r=>r.type===type)} socialSecurity={socialSecurity} search={search} setSearch={setSearch} onExport={exportReport}/> : <><ReconciliationView matmCommission={matmCommission} passbookCommission={passbookCommission} historicalWomenCspIncentive={viewingHistory ? (summary?.historical_snapshot ? (summary?.supplemental?.women_csp_incentive || null) : null) : null} viewingHistory={viewingHistory} ruralCommission={ruralCommission} dfsCommission={dfsCommission} tabCommission={tabCommission} loanLeadCommission={loanLeadCommission} apyCommission={apyCommission} summary={summary} uploadSources={uploadSources} dataError={dataError} cspData={cspData} typeData={typeData} sourceTypeData={sourceTypeData} sourceTypeTotal={sourceTypeTotal} exceptions={exceptions} pieData={pieData} search={search} setSearch={setSearch} csp="All CSPs" type="All Transaction Types" status="All Status" apiVersion={apiVersion} onShowFilters={()=>{setActive('Transaction Analysis');setShowFilters(true)}} onExport={exportReport} onExportPdf={exportPdf} pdfBusy={pdfBusy} exportBusy={exporting} onNavigate={setActive} periodKey={viewingHistory&&selectedHistory!=="current"?selectedHistory:null}/></>}</React.Suspense>
        {toast && <div className={`rr-toast ${toast.tone}`} role={toast.tone==="warn"?"alert":"status"} aria-live="polite">{toast.tone==="good"?<CheckCircle2 size={16}/>:toast.tone==="warn"?<AlertTriangle size={16}/>:<RefreshCw size={16} className="spin"/>}<span>{toast.text}</span><button type="button" aria-label="Close message" onClick={()=>setToast(null)}><X size={14}/></button></div>}
        <footer className="enterprise-footer"><span><ShieldCheck size={13}/> Financial calculations use deterministic reconciliation rules.</span><span>AI assists with data understanding and exception explanations.</span></footer>
      </main>
    </div>
  <CommandPalette open={paletteOpen} onClose={()=>setPaletteOpen(false)} items={paletteItems} onPick={onPalettePick}/>
  </div>;

}
