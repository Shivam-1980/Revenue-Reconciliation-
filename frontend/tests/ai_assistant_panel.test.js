import { describe, it, expect } from "vitest";
import fs from "node:fs";
describe("AI helper panel", () => {
  const src = fs.readFileSync("src/views/AIHarnessView.jsx", "utf8");
  it("only offers actions when the server says the assistant is on", () => {
    expect(src).toContain("const on = !!st?.enabled");
    expect(src).toMatch(/\{on \? <div className="head-actions"/);
  });
  it("labels the output as an AI draft and says nothing was sent", () => {
    expect(src).toContain("AI-generated draft");
    expect(src).toContain("Nothing was sent to the bank");
  });
});
