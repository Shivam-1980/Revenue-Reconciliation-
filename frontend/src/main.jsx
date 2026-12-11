import "./styles.css";
import "./theme.css";
import "./dark.css";
import React from "react";
import { createRoot } from "react-dom/client";
import { AuthGate, installAuthFetch } from "./auth.jsx";
import { installReadOnlyUi } from "./readonly.js";
import { App } from "./App.jsx";
import { API_BASE } from "./lib/api.js";
import { PlatformWorkspacePage } from "./views/PlatformWorkspacePage.jsx";

// Session cookie + CSRF header on every API call; a 401 returns the user to sign-in.
installAuthFetch(API_BASE);

installReadOnlyUi(API_BASE);

class FrontendErrorBoundary extends React.Component {
  constructor(props) { super(props); this.state = { error: null }; }
  static getDerivedStateFromError(error) { return { error }; }
  componentDidCatch(error, info) { console.error("Revenue Reconciliation UI render failed", error, info); }
  render() {
    if (this.state.error) return <div style={{fontFamily:"system-ui",padding:28,maxWidth:900,margin:"40px auto",background:"white",border:"1px solid #fecaca",borderRadius:12,color:"#7f1d1d"}}><h2>Dashboard could not render</h2><p>The dashboard hit an unexpected error. Reload the page; if it keeps happening, contact your administrator (technical details are in the browser console).</p><button onClick={()=>window.location.reload()} style={{padding:"10px 14px",background:"#0f766e",color:"white",border:0,borderRadius:8,cursor:"pointer"}}>Reload dashboard</button></div>;
    return this.props.children;
  }
}

const rootElement = document.getElementById("root");

if (!rootElement) throw new Error('Missing #root element in frontend/index.html');

try { localStorage.removeItem("eko_platform_token"); } catch (_) { /* drop legacy bearer tokens from older releases */ }

createRoot(rootElement).render(<FrontendErrorBoundary><AuthGate apiBase={API_BASE}>{window.location.pathname === "/platform-workspace" ? <PlatformWorkspacePage /> : <App />}</AuthGate></FrontendErrorBoundary>);
