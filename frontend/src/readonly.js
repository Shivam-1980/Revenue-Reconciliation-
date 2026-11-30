// Read-only servers (EKO_READ_ONLY=true): show a banner and switch off the buttons that would change data.
// The server refuses every change anyway; this only keeps people from clicking something that cannot work.
// Narrow on purpose: "Clear filters", "Apply", "Refresh" and other view-only buttons must keep working.
const WRITE_BUTTON = /^\s*(upload|run reconciliation|re-?run reconciliation|clear (current )?(data|workspace)|reset (data|workspace)|restore|delete|create backup)\b/i;

function disableWriteButtons(root) {
  root.querySelectorAll("button").forEach((b) => {
    if (b.dataset.roChecked === b.textContent) return;
    b.dataset.roChecked = b.textContent;
    if (WRITE_BUTTON.test(b.textContent || "") || WRITE_BUTTON.test(b.getAttribute("title") || "")) {
      b.disabled = true;
      b.title = "This server is read-only";
      b.style.opacity = "0.45";
      b.style.cursor = "not-allowed";
    }
  });
}

export function installReadOnlyUi(apiBase) {
  fetch(`${apiBase}/api/version`, { cache: "no-store" })
    .then((r) => (r.ok ? r.json() : null))
    .then((v) => {
      if (!v || !v.read_only) return;
      const bar = document.createElement("div");
      bar.textContent = "Read-only mode: you can view results and reports. Uploading, running and deleting are switched off on this server.";
      bar.setAttribute("role", "status");
      bar.style.cssText = "position:sticky;top:0;z-index:9999;padding:6px 12px;background:#fff3cd;color:#664d03;font:600 13px system-ui,sans-serif;text-align:center;border-bottom:1px solid #ffe69c";
      document.body.prepend(bar);
      disableWriteButtons(document.body);
      new MutationObserver(() => disableWriteButtons(document.body)).observe(document.body, { childList: true, subtree: true });
    })
    .catch(() => {});
}
