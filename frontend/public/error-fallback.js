// Fallback screen when the dashboard bundle fails to load. External file so the CSP does not need 'unsafe-inline' for scripts.
(function () {
  function show(title, hint, detail) {
    var root = document.getElementById('root');
    if (!root || root.querySelector('[data-frontend-error]')) return;
    root.innerHTML = '<div data-frontend-error style="font-family:system-ui;max-width:900px;margin:40px auto;padding:24px;background:#fff;border:1px solid #fecaca;border-radius:12px;color:#7f1d1d"><h2></h2><p></p><pre style="white-space:pre-wrap;background:#fff7f7;padding:12px;border-radius:8px"></pre></div>';
    root.querySelector('h2').textContent = title;
    root.querySelector('p').textContent = hint;
    root.querySelector('pre').textContent = detail;
  }
  window.addEventListener('error', function (event) {
    show('Frontend failed to load', 'Reload the page. If it keeps failing, contact your administrator.', (event && event.message) || 'Unknown JavaScript loading error');
  });
  window.addEventListener('unhandledrejection', function (event) {
    var r = event && event.reason;
    show('Frontend request failed', 'Reload the page. If it keeps failing, contact your administrator.', (r && r.message) ? String(r.message) : 'Unhandled promise rejection');
  });
})();
