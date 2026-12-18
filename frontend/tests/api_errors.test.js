import { describe, expect, it } from "vitest";
import { friendlyApiError } from "../src/lib/api.js";

describe("friendlyApiError", () => {
  it("shows a server reply that happens to contain 'upload failed' as it is, not as a connection problem", () => {
    const msg = "APY upload failed: Invalid CSP ID(s) (official 1A85xxxx IDs required): ['MALE', 'F']";
    expect(friendlyApiError(new Error(msg), "upload x.xlsx")).toBe(msg);
    expect(friendlyApiError(new Error("TAB incentive upload failed: duplicate rows"), "upload")).toContain("duplicate rows");
  });
  it("replaces the raw HTML-as-JSON parse error (gateway 502 while the API restarts) with a plain message", () => {
    const raw = "Unexpected token '<', \"<html>\r\n<h\"... is not valid JSON";
    const msg = friendlyApiError(new SyntaxError(raw), "run reconciliation");
    expect(msg).not.toMatch(/Unexpected token|valid JSON/);
    expect(msg).toMatch(/run reconciliation/);
    expect(msg).toMatch(/restarting or busy/);
    expect(friendlyApiError(new SyntaxError("Unexpected end of JSON input"), "upload")).toMatch(/restarting or busy/);
  });
  it("still turns the browser's own network errors into the connection message", () => {
    for (const m of ["Failed to fetch", "NetworkError when attempting to fetch resource.", "Load failed", "fetch failed"]) {
      expect(friendlyApiError(new TypeError(m), "upload y.xlsx")).toMatch(/^Cannot connect to the Revenue Reconciliation backend while trying to upload y\.xlsx/);
    }
  });
});
