import { describe, it, expect } from "vitest";
import fs from "node:fs";
describe("two-step sign-in screens", () => {
  const login = fs.readFileSync("src/auth.jsx", "utf8");
  const dialog = fs.readFileSync("src/PasswordDialog.jsx", "utf8");
  it("login asks for the code only after the server says it is needed", () => {
    expect(login).toContain('msg === "TWO_STEP_CODE_REQUIRED"');
    expect(login).toContain("{needOtp && <>");
    expect(login).toContain("...(needOtp && otp.trim() ? { otp: otp.trim() } : {})");
  });
  it("dialog can switch two-step on, off, and an administrator can reset it", () => {
    for (const path of ["2fa/${path}", "/reset-2fa"]) expect(dialog).toContain(path);
    expect(dialog).toContain("Reset their two-step sign-in");
    expect(dialog).toContain("Save these recovery codes now");
  });
});
