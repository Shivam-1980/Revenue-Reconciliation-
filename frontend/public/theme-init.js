// Sets the colour theme before the page paints. External file so the CSP does not need 'unsafe-inline' for scripts.
(function () {
  var mode = "light";
  try { mode = localStorage.getItem("eko.ui.theme") || "light"; } catch (e) {}
  var dark = mode === "dark" || (mode === "system" && window.matchMedia && window.matchMedia("(prefers-color-scheme: dark)").matches);
  document.documentElement.setAttribute("data-theme", dark ? "dark" : "light");
})();
