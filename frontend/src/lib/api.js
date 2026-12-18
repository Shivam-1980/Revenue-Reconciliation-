// Same host as the page, so the SameSite=Strict session cookie is always first-party.
// A build served together with the API behind nginx (Docker) sets VITE_API_BASE=same-origin: every call then stays on the
// page's own address (/api/...). Any other value is used as the API address; unset keeps the local default (port 8000).
export const RAW_API_BASE = import.meta.env.VITE_API_BASE;

export const API_BASE = RAW_API_BASE === "same-origin" ? "" : (RAW_API_BASE || `${window.location.protocol}//${window.location.hostname}:8000`);

export const friendlyApiError = (error, action = "request") => {
  const message = String(error?.message || error || "");
  // A gateway error page (HTML, e.g. 502 while the API restarts) read as JSON throws "Unexpected token '<' ... is not valid JSON".
  // That text means nothing to a user: say what happened and what to do.
  if (/unexpected token\s*'?<|is not valid json|unexpected end of json|json\.parse/i.test(message)) {
    return `The server did not give a proper answer while trying to ${action}. It was probably restarting or busy. Wait about a minute, open Data Upload to see which files are still loaded (use Restore month files if any are missing), then try again. If it keeps happening, tell your administrator.`;
  }
  // Only the browser's own network-error texts mean "cannot connect". They START the message ("Failed to fetch", "NetworkError when
  // attempting to fetch resource", Safari "Load failed"). A server reply such as "APY upload failed: duplicate CSP IDs" also contains
  // "load failed" inside "upload failed" and must be shown as it is, not as a connection problem.
  if (/^\s*(failed to fetch|networkerror|load failed|fetch failed)/i.test(message)) {
    return `Cannot connect to the Revenue Reconciliation backend while trying to ${action}. ${API_BASE ? `The backend API at ${API_BASE} is not responding. Close any duplicate project windows, run start.bat from the extracted project folder, and wait for READY. If it still fails, run diagnostics_backend.bat and inspect backend_runtime.log.` : "The server is not responding. Check your connection, wait a moment and try again, or contact your administrator."} The selected file has not been confirmed as uploaded; retry only after the health URL opens.`;
  }
  return message || `The backend could not ${action}. Check the backend window for details.`;
};

// localStorage can throw (blocked storage, private mode): reads never break the page.
export const readStore = key => { try { return localStorage.getItem(key); } catch (_) { return null; } };

// The file name the server chose (Content-Disposition), else the fallback. The header is readable only on the same
// origin, which is how the hosted app runs; the local app (API on another port) uses the fallback name.
const fileNameFrom = (response, fallback) => {
  const cd = response.headers.get("Content-Disposition") || "";
  const m = /filename\*=UTF-8''([^;]+)|filename="?([^";]+)"?/i.exec(cd);
  try { return m ? decodeURIComponent((m[1] || m[2]).trim()) : fallback; } catch (_) { return fallback; }
};

// Downloads an API file (Excel/CSV) through fetch, so the session cookie, CSRF and SSO bearer token all apply, then
// saves it with a temporary link. Returns {name, size}; throws with the server's message when the server refuses.
export async function downloadFile(url, fallbackName) {
  const r = await fetch(url);
  if (!r.ok) {
    const d = await r.json().catch(() => ({}));
    throw new Error(typeof d?.detail === "string" ? d.detail : `The download failed (HTTP ${r.status}).`);
  }
  const blob = await r.blob();
  if (!blob.size) throw new Error("The server returned an empty file.");
  const name = fileNameFrom(r, fallbackName);
  const href = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = href; a.download = name; a.rel = "noopener"; a.style.display = "none";
  document.body.appendChild(a); a.click(); a.remove();
  // Revoked only after the browser has had time to start saving (revoking at once cancels large files in some browsers).
  setTimeout(() => URL.revokeObjectURL(href), 60000);
  return { name, size: blob.size };
}
