// @vitest-environment jsdom
import React from "react";
import { createRoot } from "react-dom/client";
import { act } from "react-dom/test-utils";
import { afterEach, describe, expect, it, vi } from "vitest";
import fs from "node:fs";
import { PenaltyDetailsDialog } from "../src/views/PenaltyDetailsDialog.jsx";

const DATA = {
  available: true, source: "BC Report NOV.xlsx", total_deducted: 2000, penalised_csps: 2, penalty_sheet_total: 3000, circle_statement_total: 2000,
  checks: { lines_vs_penalty_sheet: "DIFFERENCE", lines_vs_circle_statement: "MATCHED", csps_needing_attention: 1 },
  by_type: [{ penalty_type: "PENALTY FOR CSP INACTIVITY", csp_count: 2, amount: 2000 }], by_circle: [{ circle: "Lucknow", csp_count: 2, amount: 2000 }],
  rows: [
    { csp_id: "1A850009", csp_name: "NOT DEDUCTED", circle: null, penalty_types: [], deducted_amount: null, penalty_sheet_realised: 1000, status: "NOT_DEDUCTED_BY_BC" },
    { csp_id: "1A850001", csp_name: "ASHA DEVI", circle: "Lucknow", penalty_types: ["PENALTY FOR CSP INACTIVITY"], deducted_amount: 1000, penalty_sheet_realised: 1000, status: "MATCHED" },
  ],
};
let root, host;
afterEach(() => { act(() => root?.unmount()); host?.remove(); vi.restoreAllMocks(); });
const open = async (props, reply) => {
  const f = vi.fn(async () => reply);
  vi.stubGlobal("fetch", f);
  host = document.createElement("div"); document.body.appendChild(host); root = createRoot(host);
  await act(async () => { root.render(<PenaltyDetailsDialog onClose={() => {}} {...props} />); });
  await act(async () => { await new Promise(r => setTimeout(r, 20)); });
  return f;
};
const ok = (d) => ({ ok: true, status: 200, text: async () => JSON.stringify(d) });

describe("Penalty details dialog", () => {
  it("lists every penalised CSP with the checks and asks the current-month endpoint", async () => {
    const f = await open({}, ok(DATA));
    expect(f.mock.calls[0][0]).toMatch(/\/api\/reconciliation\/penalty-details$/);
    const t = document.body.textContent;
    expect(t).toContain("−₹2,000"); expect(t).toContain("1A850001"); expect(t).toContain("ASHA DEVI"); expect(t).toContain("Lucknow");
    expect(t).toContain("In penalty sheet, not deducted"); expect(t).toContain("1 CSP(s) need a look");
    expect(t).toContain("CSP lines vs penalty sheet: differs");
  });
  it("asks the saved-month endpoint for a saved month", async () => {
    const f = await open({ periodKey: "2026-09" }, ok(DATA));
    expect(f.mock.calls[0][0]).toMatch(/\/api\/reconciliation\/history\/2026-09\/penalty-details$/);
  });
  it("shows a plain message, not a JSON parse error, when the server sends an error page", async () => {
    await open({}, { ok: false, status: 502, text: async () => "<html><h1>502</h1></html>" });
    expect(document.body.textContent).not.toMatch(/Unexpected token/);
    expect(document.body.textContent).toMatch(/restarting or busy/);
  });
  it("is opened from the Penalty cards of the dashboard", () => {
    const src = fs.readFileSync("src/views/ReconciliationView.jsx", "utf8");
    expect(src.match(/\{\.\.\.clickable\}/g).length).toBe(3);
    expect(src).toContain("<PenaltyDetailsDialog");
  });
});
