import React, { useEffect, useState } from "react";
import { createPortal } from "react-dom";

const MIN = 14;
const box = { position: "fixed", inset: 0, background: "rgba(15,23,42,.55)", display: "flex", alignItems: "flex-start", justifyContent: "center", zIndex: 2147483000, overflowY: "auto", padding: "5vh 12px" };
const card = { background: "#fff", color: "#0f172a", borderRadius: 12, padding: 20, width: "min(420px, 94vw)", fontSize: 14, lineHeight: 1.4, boxShadow: "0 20px 60px rgba(0,0,0,.35)" };
const label = { display: "block", fontSize: 13, fontWeight: 600, lineHeight: 1.3 };
const btn = { padding: "8px 14px", fontSize: 14, borderRadius: 8, border: "1px solid #0f766e", background: "#0f766e", color: "#fff", cursor: "pointer" };
const tabBtn = (on) => ({ padding: "6px 10px", fontSize: 13, borderRadius: 8, border: "1px solid #94a3b8", background: on ? "#e2e8f0" : "#fff", color: "#0f172a", fontWeight: on ? 700 : 400, cursor: "pointer" });
const input = { display: "block", width: "100%", height: 38, padding: "6px 10px", fontSize: 14, marginTop: 4, marginBottom: 12, border: "1px solid #94a3b8", borderRadius: 8, boxSizing: "border-box", background: "#fff", color: "#0f172a" };
const note = (bad) => ({ margin: "8px 0", padding: 10, borderRadius: 8, background: bad ? "#fee2e2" : "#dcfce7", color: "#0f172a", fontSize: 13 });

const detail = async (r, fallback) => {
  try { const d = await r.json(); if (typeof d.detail === "string") return d.detail; if (Array.isArray(d.detail)) return `New password must be at least ${MIN} characters.`; } catch (_) { /* not JSON */ }
  return fallback;
};

/** Change my own password; administrators also get "Reset a user's password" (the forgot-password path). */
export function PasswordDialog({ apiBase, user, onClose, onPasswordChanged }) {
  const isAdmin = ["org_admin", "super_admin"].includes(String(user?.role || ""));
  const [tab, setTab] = useState("mine");
  const [current, setCurrent] = useState(""); const [next, setNext] = useState(""); const [again, setAgain] = useState("");
  const [users, setUsers] = useState([]); const [target, setTarget] = useState(""); const [chosen, setChosen] = useState("");
  const [msg, setMsg] = useState(null); const [temp, setTemp] = useState(""); const [busy, setBusy] = useState(false);
  const json = { "Content-Type": "application/json" };

  useEffect(() => {
    if (!isAdmin) return;
    fetch(`${apiBase}/api/auth/users`).then(r => r.ok ? r.json() : { items: [] })
      .then(d => setUsers((d.items || []).filter(u => u.id !== user?.sub && u.active))).catch(() => {});
  }, [apiBase, isAdmin, user]);

  const changeMine = async (e) => {
    e.preventDefault(); setMsg(null);
    if (next.length < MIN) return setMsg({ bad: true, text: `New password must be at least ${MIN} characters.` });
    if (next !== again) return setMsg({ bad: true, text: "The two new passwords do not match." });
    setBusy(true);
    try {
      const r = await fetch(`${apiBase}/api/auth/password`, { method: "POST", headers: json, body: JSON.stringify({ current_password: current, new_password: next }) });
      if (!r.ok) return setMsg({ bad: true, text: await detail(r, "Could not change the password.") });
      setMsg({ text: "Password changed. Please sign in again with the new password." });
      setTimeout(() => onPasswordChanged?.(), 1200);
    } catch (_) { setMsg({ bad: true, text: "Cannot connect to the backend." }); } finally { setBusy(false); }
  };

  const resetUser = async (e) => {
    e.preventDefault(); setMsg(null); setTemp("");
    if (!target) return setMsg({ bad: true, text: "Choose a user." });
    if (chosen && chosen.length < MIN) return setMsg({ bad: true, text: `Password must be at least ${MIN} characters (or leave blank to generate one).` });
    setBusy(true);
    try {
      const r = await fetch(`${apiBase}/api/auth/users/${encodeURIComponent(target)}/reset-password`, { method: "POST", headers: json, body: JSON.stringify(chosen ? { new_password: chosen } : {}) });
      if (!r.ok) return setMsg({ bad: true, text: await detail(r, "Could not reset the password.") });
      const d = await r.json();
      if (d.temporary_password) setTemp(d.temporary_password);
      setMsg({ text: `Password reset for ${d.email}. Their old sessions were signed out.` }); setChosen("");
    } catch (_) { setMsg({ bad: true, text: "Cannot connect to the backend." }); } finally { setBusy(false); }
  };

  // Rendered straight into <body>: inside the sticky top bar its fixed position is trapped by that bar and it slides behind the page.
  return createPortal(<div style={box} role="dialog" aria-modal="true" aria-label="Password">
    <div style={card}>
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
        <h2 style={{ margin: 0, fontSize: 18, color: "#0f172a" }}>Password</h2>
        <button type="button" onClick={onClose} aria-label="Close" style={{ background: "none", border: 0, fontSize: 22, cursor: "pointer", color: "#0f172a" }}>×</button>
      </div>
      {isAdmin && <div style={{ display: "flex", gap: 8, margin: "12px 0", flexWrap: "wrap" }}>
        <button type="button" onClick={() => { setTab("mine"); setMsg(null); setTemp(""); }} style={tabBtn(tab === "mine")}>Change my password</button>
        <button type="button" onClick={() => { setTab("reset"); setMsg(null); }} style={tabBtn(tab === "reset")}>Reset a user's password</button>
      </div>}
      {tab === "mine" && <form onSubmit={changeMine}>
        <label style={label}>Current password<input type="password" autoComplete="current-password" value={current} onChange={e => setCurrent(e.target.value)} style={input}/></label>
        <label style={label}>New password (min {MIN} characters)<input type="password" autoComplete="new-password" value={next} onChange={e => setNext(e.target.value)} style={input}/></label>
        <label style={label}>Repeat new password<input type="password" autoComplete="new-password" value={again} onChange={e => setAgain(e.target.value)} style={input}/></label>
        <button type="submit" style={{ ...btn, opacity: 1 }} disabled={busy || !current || !next}>{busy ? "Saving…" : "Change password"}</button>
      </form>}
      {tab === "reset" && <form onSubmit={resetUser}>
        <p style={{ fontSize: 13, color: "#475569", margin: "0 0 10px" }}>For someone who forgot their password. Leave the password blank to generate a strong one-time password that is shown here once.</p>
        <label style={label}>User<select value={target} onChange={e => setTarget(e.target.value)} style={input}>
          <option value="">Choose a user…</option>
          {users.map(u => <option key={u.id} value={u.id}>{u.email} ({u.role})</option>)}
        </select></label>
        <label style={label}>New password (optional)<input type="text" autoComplete="off" value={chosen} onChange={e => setChosen(e.target.value)} style={input}/></label>
        <button type="submit" style={{ ...btn, opacity: 1 }} disabled={busy || !target}>{busy ? "Resetting…" : "Reset password"}</button>
        {temp && <div style={note(false)}>Temporary password (copy it now, it is not shown again):<br/><strong style={{ fontFamily: "monospace", userSelect: "all" }}>{temp}</strong></div>}
      </form>}
      {msg && <div role="status" style={note(msg.bad)}>{msg.text}</div>}
    </div>
  </div>, document.body);
}
