import React, { useMemo, useState } from "react";
import { AlertTriangle, ArrowUpRight, Search, X } from "lucide-react";
import { fmt } from "../lib/format.js";

export function ExecutiveKpi({icon:Icon,label,value,meta,tone='slate',warning=false}){return <div className={`exec-kpi ${tone}`}><div className="exec-kpi-top"><div className="exec-icon"><Icon size={17}/></div>{warning?<span className="kpi-warning">Needs review</span>:<ArrowUpRight size={14} className="kpi-arrow"/>}</div><div className="exec-label">{label}</div><div className="exec-value">{value}</div><div className="exec-meta">{meta}</div></div>}

export function ControlLine({icon:Icon,title,text,good=false}){return <div className="control-line"><div className={`control-icon ${good?'good':''}`}><Icon size={14}/></div><div><strong>{title}</strong><span>{text}</span></div></div>}

export function AnalysisSearch({search,setSearch}){return <div className="rr-analysis-search"><Search size={14}/><input autoComplete="off" value={search} onChange={e=>setSearch(e.target.value)} placeholder="Search CSP or transaction type"/>{search&&<button className="rr-text-btn" onClick={()=>setSearch('')}><X size={13}/></button>}</div>}

export function PageToolbar({overline,title,text,children}){return <div className="rr-analysis-toolbar"><div><span className="rr-overline">{overline}</span><h2>{title}</h2><p>{text}</p></div>{children&&<div className="rr-toolbar-actions">{children}</div>}</div>}

export function MiniStats({items}){return <div className="rr-mini-grid">{items.map(([label,value,tone])=><div key={label} className={tone?`rr-mini-${tone}`:''}><span>{label}</span><b>{value}</b></div>)}</div>}

export function SearchField({value,onChange,onSubmit,placeholder,onClear}){return <div className="rr-analysis-search"><Search size={14}/><input autoComplete="off" value={value} onChange={e=>onChange(e.target.value)} onKeyDown={e=>e.key==='Enter'&&onSubmit&&onSubmit()} placeholder={placeholder}/>{value&&<button className="rr-text-btn" onClick={onClear||(()=>onChange(''))}><X size={13}/></button>}</div>}

export function Pager({from,to,total,canPrev,canNext,onPrev,onNext}){return <div className="rr-pager"><span>Showing <b>{from}</b> to <b>{to}</b> of <b>{total}</b></span><div><button className="rr-btn rr-secondary small" disabled={!canPrev} onClick={onPrev}>Previous</button><button className="rr-btn rr-secondary small" disabled={!canNext} onClick={onNext}>Next</button></div></div>}

export function Notice({tone='info',icon:Icon=AlertTriangle,title,children}){return <div className={`rr-notice ${tone}`}><Icon size={16}/><div><strong>{title}</strong><span>{children}</span></div></div>}

export function useFacets(rows,defs){
  const [vals,setVals]=useState(()=>Object.fromEntries(defs.map(d=>[d.key,d.all])));
  const match=(r,skip)=>defs.every(d=>d.key===skip||vals[d.key]===d.all||d.get(r)===vals[d.key]);
  const filtered=useMemo(()=>rows.filter(r=>match(r,null)),[rows,vals]);
  const groups=defs.map(d=>{
    const base=rows.filter(r=>match(r,d.key)); const counts={}; base.forEach(r=>{const v=d.get(r);counts[v]=(counts[v]||0)+1});
    const allCounts={}; rows.forEach(r=>{const v=d.get(r);allCounts[v]=(allCounts[v]||0)+1});
    const list=d.opts||Object.keys(allCounts).sort((a,b)=>allCounts[b]-allCounts[a]).map(v=>[v,v]);
    return {key:d.key,label:d.label,all:d.all,select:d.select,value:vals[d.key],set:v=>setVals(o=>({...o,[d.key]:v})),
      options:[[d.all,d.allLabel||"All",base.length]].concat(list.map(([v,l])=>[v,l,counts[v]||0]))};
  });
  const reset=()=>setVals(Object.fromEntries(defs.map(d=>[d.key,d.all])));
  return {groups,filtered,reset,active:groups.filter(g=>g.value!==g.all).length};
}

export function FilterBar({groups,total,shown,extraActive,onReset}){
  const active=groups.filter(g=>g.value!==g.all);
  return <div className="rr-fbar">
    {groups.map(g=><div className="rr-fgroup" key={g.key}><span className="rr-flabel">{g.label}</span>
      {g.select
        ? <select value={g.value} onChange={e=>g.set(e.target.value)}>{g.options.map(([v,l,c])=><option key={v} value={v}>{l} ({fmt(c)})</option>)}</select>
        : <div className="rr-chips">{g.options.map(([v,l,c])=><button key={v} className={g.value===v?"on":c===0?"zero":""} disabled={c===0&&g.value!==v} onClick={()=>g.set(v)}>{l}<em>{fmt(c)}</em></button>)}</div>}
    </div>)}
    <div className="rr-fsum"><span>Showing <b>{fmt(shown)}</b> of <b>{fmt(total)}</b></span>
      {active.map(g=>{const o=g.options.find(x=>x[0]===g.value);return <button key={g.key} className="rr-chip-x" onClick={()=>g.set(g.all)}>{g.label}: {o?o[1]:g.value} <X size={11}/></button>})}
      {(active.length>0||extraActive)&&<button className="rr-text-btn rr-clear" onClick={onReset}>Clear all filters</button>}
    </div>
  </div>
}

export const DIFF_OPTS=[["more","File has more"],["less","Bank has more"],["same","Same count"],["none","Not in bank report"]];

export const diffKind=(file,bank)=>bank==null?"none":file>bank?"more":file<bank?"less":"same";

export function Kpi({icon:Icon,label,value,meta,positive,warning,sourceLabel,sourceType}){return <div className="kpi-card"><div className="kpi-top"><div className="kpi-icon"><Icon size={17}/></div>{warning&&<span className="trend warn">Needs attention</span>}</div><div className="kpi-label">{label}</div><div className="kpi-source"><span>{sourceType || "Source"}</span><strong title={sourceLabel || ""}>{sourceLabel || "Current uploaded data"}</strong></div><div className="kpi-value">{value}</div><div className="kpi-meta">{meta}</div></div>}

// `action` is either a ready control (a button with its own onClick) or plain text such as a count. Text is shown as a
// label, never as a button: a button that does nothing looks broken, and a button inside a button is invalid HTML.
export function CardHeader({title,subtitle,action}){return <div className="card-header"><div><h3>{title}</h3><p>{subtitle}</p></div>{action&&(React.isValidElement(action)?action:<span className="text-btn" role="note">{action}</span>)}</div>}

export function LegendRow({color,label,value}){return <div className="legend-row"><span><i style={{background:color}}></i>{label}</span><b>{value}</b></div>}

export function StatusBadge({status}){const cls=String(status).toLowerCase().replace(/\s+/g,"-");return <span className={`status ${cls}`}>{status}</span>}

export function Insight({icon:Icon,title,text,tone}){return <div className={`insight ${tone}`}><Icon size={17}/><div><strong>{title}</strong><span>{text}</span></div></div>}
