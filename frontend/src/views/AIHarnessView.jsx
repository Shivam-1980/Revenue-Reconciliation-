import React from "react";
import { AlertTriangle, RefreshCw, ShieldCheck, Sparkles, SearchCheck } from "lucide-react";
import { CardHeader, Insight } from "../components/common.jsx";
import { fmt } from "../lib/format.js";
import { API_BASE } from "../lib/api.js";

async function assistantCall(path, body) {
  const r = await fetch(`${API_BASE}/api/ai-harness/assistant/${path}`, {method: body ? "POST" : "GET", headers: body ? {"Content-Type": "application/json"} : undefined, body: body ? JSON.stringify(body) : undefined});
  let d = {}; try { d = await r.json(); } catch { /* non-JSON error page */ }
  if (!r.ok) throw new Error(d.detail || `The assistant answered with an error (${r.status}).`);
  return d;
}

// Optional LLM helper. It explains and drafts text only; every number in an answer is checked against the engine result on the server.
function AssistantPanel({cases}) {
  const [st, setSt] = React.useState(null);
  const [busy, setBusy] = React.useState("");
  const [out, setOut] = React.useState(null);
  const [err, setErr] = React.useState("");
  React.useEffect(() => { assistantCall("status").then(setSt).catch(() => setSt({enabled: false, message: "Assistant status is not available."})); }, []);
  const run = async (key, path, body) => { setBusy(key); setErr(""); setOut(null); try { setOut({...(await assistantCall(path, body)), title: key}); } catch (e) { setErr(e.message); } finally { setBusy(""); } };
  const on = !!st?.enabled;
  return <div className="card">
    <CardHeader title="AI helper (optional)" subtitle="Explains differences and drafts notes. It never calculates, never changes data, and never sends anything."/>
    <p className="muted">{st ? st.message : "Checking…"}{on ? ` Model: ${st.model}.` : ""}</p>
    {on ? <div className="head-actions" style={{display:"flex",flexWrap:"wrap",gap:8}}>
      <button className="secondary-btn" disabled={!!busy || !(cases||[]).length} onClick={() => run("Draft note to the bank", "bank-note", {limit: 10})}>{busy === "Draft note to the bank" ? "Drafting…" : "Draft note to the bank (top 10)"}</button>
      {(cases||[]).slice(0, 5).map(c => <button key={c.case_id} className="secondary-btn" disabled={!!busy} onClick={() => run(`Explain ${c.case_id}`, "explain", {case_id: c.case_id})}>{busy === `Explain ${c.case_id}` ? "Explaining…" : `Explain ${c.csp_id || c.case_id}`}</button>)}
    </div> : null}
    {err ? <p className="error-text">{err}</p> : null}
    {out ? <div style={{marginTop:12}}>
      <strong>{out.title}</strong> <span className="muted">· AI-generated draft · please read before using</span>
      <pre style={{whiteSpace:"pre-wrap",overflowWrap:"anywhere",fontSize:13,marginTop:8}}>{out.text}</pre>
      <p className="muted">Figures in this text were checked against the engine result. CSP ids were replaced by tokens before sending. Nothing was sent to the bank.</p>
    </div> : null}
  </div>;
}

export function AIHarnessView({report,busy,error,onRun,onRunTool,toolResult,toolBusy}) {
  const priorityCounts = report?.agent_summary?.priority_counts || {};
  return <section className="view-stack">
    <div className="card">
      <CardHeader title="AI Reconciliation Harness — Phase 2" subtitle="Evidence-grounded investigation queue. Prioritization is deterministic; financial calculations and approvals remain controlled."/>
      <div className="insight-list">
        <Insight icon={ShieldCheck} title="Read-only financial controls" text="The agent cannot change commission values, approved SBI rules, mappings, or CSP identities." tone="success"/>
        <Insight icon={SearchCheck} title="Prioritized investigation queue" text="Exceptions are ranked using status, count variance, financial gap and rule-approval evidence. Scores are review-order heuristics, not probabilities." tone="info"/>
        <Insight icon={AlertTriangle} title="Human approval required" text="Suggested causes are hypotheses. Rule changes, identity corrections and settlement decisions require evidence and explicit approval." tone="warning"/>
      </div>
      <div className="head-actions" style={{marginTop:16}}>
        <button className="primary-btn" onClick={onRun} disabled={busy}>{busy?<><RefreshCw size={15} className="spin"/> Prioritizing…</>:<><Sparkles size={15}/> Prioritize Current Exceptions</>}</button>
        <span className="muted">Phase 2 · deterministic triage · no external LLM configured</span>
      </div>
      {error?<p className="error-text">{error}</p>:null}
      <AssistantPanel cases={report?.cases}/>
      <div className="card">
        <CardHeader title="Read-only investigation tools" subtitle="Use the existing deterministic services through the allow-listed tool interface."/>
        <div className="head-actions" style={{display:"flex",flexWrap:"wrap",gap:8}}>
          {[
            ["validate_upload","Validate uploads"],
            ["resolve_csp_identity","Resolve CSP identity"],
            ["calculate_expected_commission","Calculate expected commission"],
            ["reconcile_period","Run reconciliation"],
            ["explain_variance","Explain variance"],
            ["calculate_kpi","Calculate KPI"]
          ].map(([tool,label])=><button key={tool} className="secondary-btn" onClick={()=>onRunTool(tool)} disabled={!!toolBusy}>{toolBusy===tool?"Running…":label}</button>)}
        </div>
        {toolResult?<pre style={{whiteSpace:"pre-wrap",overflowWrap:"anywhere",maxHeight:360,overflow:"auto",fontSize:12,marginTop:12}}>{JSON.stringify(toolResult,null,2)}</pre>:null}
      </div>
    </div>
    {report?<>
      <div className="metric-grid">
        <div className="metric-card"><span>Total result groups</span><strong>{fmt(report.total_result_groups)}</strong></div>
        <div className="metric-card"><span>Exception groups</span><strong>{fmt(report.exception_groups)}</strong></div>
        <div className="metric-card"><span>Cases returned</span><strong>{fmt(report.cases_returned)}</strong></div>
        <div className="metric-card"><span>P1 urgent</span><strong>{fmt(priorityCounts["P1 - URGENT"]||0)}</strong></div>
        <div className="metric-card"><span>P2 high</span><strong>{fmt(priorityCounts["P2 - HIGH"]||0)}</strong></div>
      </div>
      <div className="card">
        <CardHeader title="Prioritized investigation queue" subtitle={`Generated ${report.generated_at_utc || ""} · source fingerprint ${String(report.source_metadata_sha256||"").slice(0,16)}…`}/>
        {report.agent_summary?<p className="muted">{report.agent_summary.prioritization}. Queue size: {fmt(report.agent_summary.queue_size)}. Scores do not modify KPI or settlement values.</p>:null}
        {(report.cases||[]).length ? <div className="table-wrap"><table><thead><tr><th>Rank</th><th>Priority</th><th>Score</th><th>Case</th><th>CSP</th><th>Transaction type</th><th>Status</th><th>Cause hypothesis</th><th>Priority reasons</th><th>Recommended checks</th><th>Decision</th></tr></thead><tbody>{report.cases.map(c=><tr key={c.case_id}><td>{c.queue_rank ?? "—"}</td><td>{c.priority_band || "UNRANKED"}</td><td>{c.priority_score ?? "—"}</td><td>{c.case_id}</td><td>{c.csp_id||"N/A"}</td><td>{c.transaction_type||"N/A"}</td><td>{c.status}</td><td>{c.root_cause_hypothesis}</td><td><ul>{(c.priority_reasons||[]).map((a,i)=><li key={i}>{a}</li>)}</ul></td><td><ul>{c.recommended_checks.map((a,i)=><li key={i}>{a}</li>)}</ul></td><td>{c.decision}</td></tr>)}</tbody></table></div>:<p>No exception groups were returned for the current reconciliation result.</p>}
        <p className="muted">Priority is a deterministic review-order heuristic, not an AI confidence score. No financial values or rules were modified; all proposed fixes require source evidence, regression tests and approval.</p>
      </div>
    </>:null}
  </section>;
}
