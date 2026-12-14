import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { installFakeBackend } from "./fakeBackend.js";

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
async function until(check, what, timeout = 30000) {
  const end = Date.now() + timeout;
  while (Date.now() < end) {
    try { const v = check(); if (v) return v; } catch (e) { /* not there yet */ }
    await sleep(50);
  }
  throw new Error(`Timed out waiting for ${what}`);
}
const main = () => document.querySelector("main");
const text = () => (main()?.innerText ?? main()?.textContent ?? "");
const click = (el) => el.dispatchEvent(new MouseEvent("click", { bubbles: true }));
const filtersButton = () => [...document.querySelectorAll("button")].find((b) => /^\s*Filters/.test(b.textContent));
const navTo = async (name) => {
  const el = [...document.querySelectorAll("nav *, aside *")].find((e) => e.children.length === 0 && e.textContent.trim() === name);
  expect(el, `sidebar item ${name}`).toBeTruthy();
  click(el);
  await sleep(300);
};
async function boot(opts) {
  document.body.innerHTML = '<div id="root"></div>';
  const calls = installFakeBackend(opts);
  vi.resetModules();
  await import("../src/main.jsx");
  await until(() => main(), "the signed-in app to render");
  return calls;
}
const runReconciliation = async () => {
  const btn = await until(() => [...document.querySelectorAll("button")].find((b) => /Run Reconciliation/.test(b.textContent)), "Run Reconciliation button");
  click(btn);
  await until(() => /Financial control tower/.test(text()), "the dashboard after the run");
};

describe("dashboard", () => {
  beforeEach(() => {
    vi.spyOn(console, "error").mockImplementation(() => {});
    vi.spyOn(console, "warn").mockImplementation(() => {});
  });
  afterEach(() => { document.body.innerHTML = ""; vi.restoreAllMocks(); });

  it("shows the empty state, not an error, when nothing has been uploaded", async () => {
    await boot({ withData: false });
    await until(() => /Ready to reconcile/.test(text()), "empty-state heading");
    expect(document.body.textContent).not.toMatch(/could not render/i);
  });

  it("keeps the current workspace on a page reload (clearing is an explicit, confirmed action)", async () => {
    const calls = await boot({ withData: true });
    await until(() => /Ready to reconcile|Financial control tower/.test(text()), "first screen");
    await sleep(500);
    expect(calls.some((c) => c.includes("clear-current-data"))).toBe(false);
  });

  it("renders the reconciliation dashboard with no NaN or undefined after a run", async () => {
    await boot({ withData: true });
    await runReconciliation();
    const t = text();
    expect(t).not.toMatch(/\b(NaN|undefined|\[object Object\]|Infinity)\b/);
    expect(t).toMatch(/Complete transaction-type control/);
  });

  it("shows RD OPEN (never RD ACCOUNT) and the penalty line in the transaction-type table", async () => {
    await boot({ withData: true });
    await runReconciliation();
    const rows = [...document.querySelectorAll(".rr-type-table tbody tr")].map((r) => r.textContent);
    expect(rows.some((r) => r.includes("RD OPEN"))).toBe(true);
    expect(rows.some((r) => r.includes("RD ACCOUNT"))).toBe(false);
    expect(rows.some((r) => r.includes("PENALTY FOR CSP INACTIVITY") && r.includes("2,000"))).toBe(true);
    // the penalty sheet in the BC workbook is matched with the deducted lines, CSP by CSP
    expect(rows.find((r) => r.includes("PENALTY FOR CSP INACTIVITY"))).toMatch(/2 CSPs matched/);
  });

  it("lists every product the bank paid on, with 'Data not available' for the ones without transaction data", async () => {
    await boot({ withData: true });
    await runReconciliation();
    const rows = [...document.querySelectorAll(".rr-type-table tbody tr")].map((r) => r.textContent);
    const avg = rows.find((r) => r.includes("AVERAGE BALANCE MAINTENANCE"));
    expect(avg).toBeTruthy();
    expect(avg).toMatch(/Data not available/);
    expect(avg).toMatch(/3,219,414\.12|32,19,414\.12|3,219,414/);
    expect(rows.some((r) => r.includes("NEFT") && r.includes("Data not available"))).toBe(true);
    expect(rows.some((r) => r.includes("PMSBY") && r.includes("Data not available"))).toBe(false);
    expect(text()).toMatch(/Products in BC report/);
  });

  it("lists every product once: no product appears in two rows of the transaction-type table", async () => {
    await boot({ withData: true });
    await runReconciliation();
    const rows = [...document.querySelectorAll(".rr-type-table tbody tr")].map((r) => r.textContent);
    expect(rows.length).toBeGreaterThan(3);
    for (const product of ["STDR OPEN", "RD OPEN", "CASH WITHDRAWAL", "PERSONAL LOAN LEAD GENERATION", "P SEGMENT GOLD LOAN LEAD GENERATION"]) {
      expect(rows.filter((r) => r.toUpperCase().startsWith(product)).length, product).toBe(1);
    }
    expect(rows.find((r) => r.toUpperCase().startsWith("STDR OPEN"))).toMatch(/Data not available/);
  });

  it("keeps types the bank has no line for out of the BC-product table and lists them separately", async () => {
    await boot({ withData: true });
    await runReconciliation();
    const mainRows = [...document.querySelectorAll(".rr-type-table")][0].querySelectorAll("tbody tr");
    expect([...mainRows].some((r) => r.textContent.toUpperCase().startsWith("PPF SSA TXN"))).toBe(false);
    const block = await until(() => document.querySelector("[data-testid=source-only-types]"), "the source-only section");
    expect(block.textContent).toMatch(/PPF SSA TXN/);
    // the headline count is the number of rows in the main table
    const headline = [...document.querySelectorAll(".rr-type-summary-strip > div")].find((d) => /Transaction types \/ controls/.test(d.textContent));
    expect(Number(headline.querySelector("b").textContent.replace(/,/g, ""))).toBe(mainRows.length);
  });

  it("shows the Initial Deposit slab card below the transaction-type table, not above it", async () => {
    await boot({ withData: true });
    await runReconciliation();
    const typeCard = await until(() => document.querySelector(".rr-type-reconciliation-card"), "the transaction-type card");
    const slabCard = await until(() => [...document.querySelectorAll("section")].find((x) => /Initial Deposit amount-slab calculation/.test(x.textContent) && x.querySelectorAll("section").length === 0), "the Initial Deposit card");
    expect(typeCard.compareDocumentPosition(slabCard) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  });

  it("has no Filters button on the Dashboard", async () => {
    await boot({ withData: true });
    await runReconciliation();
    expect(filtersButton()).toBeUndefined();
  });

  it.each([
    ["Transaction Analysis", 1],
    ["CSP Analysis", 1],
    ["Exception Center", 3],
  ])("%s has its own filters (%i dropdowns)", async (page, selects) => {
    await boot({ withData: true });
    await runReconciliation();
    await navTo(page);
    const btn = await until(filtersButton, `${page} Filters button`);
    click(btn);
    const panel = await until(() => document.querySelector(".enterprise-filter select")?.closest(".enterprise-filter"), "filter panel");
    expect(panel.querySelectorAll("select").length).toBe(selects);
  });

  it("Exception Breakdown tells what to claim from the bank for count mismatch and missing commission", async () => {
    await boot({ withData: true });
    await runReconciliation();
    await until(() => /Exception Breakdown|Why groups are not reconciled/i.test(text()), "the exception breakdown");
    const t = text();
    expect(t).toMatch(/15 groups: BC count lower, 120 txns to claim from bank/);
    expect(t).toMatch(/Not received \(Repeat & Unexplained\)\s*25/);
    expect(t).toMatch(/bank paid less 20 \+ bank paid nothing 5, after removing 30 repeats/);
    expect(t).toMatch(/5 groups: BC count higher, 9 txns to verify on our side/);
    expect(t).toMatch(/Bank paid nothing · claim .*528\.25 for 67 txns/);
  });

  it("a saved month shows its own uploaded data on Successful Transactions, BC Commission Data, Data Processing, Traceability and Period Analysis", async () => {
    const calls = await boot({ withData: false, history: true });
    const select = await until(() => document.querySelector(".history-selector-label select"), "the reconciled-month selector");
    await until(() => select.querySelectorAll("option").length > 1, "the saved month in the list");
    select.value = "2026-08";
    select.dispatchEvent(new Event("change", { bubbles: true }));
    await until(() => /Viewing saved reconciliation/.test(document.body.textContent), "the saved month to open");
    for (const [page, pattern] of [["Successful Transactions", /source-data\/transactions\?.*period_key=2026-08/], ["BC Commission Data", /source-data\/commission\?.*period_key=2026-08/], ["Data Processing", /processing\/summary\?period_key=2026-08/], ["Transaction Traceability", /operational\/transactions\?.*period_key=2026-08/], ["Period Analysis", /reconciliation\/time\?.*period_key=2026-08/]]) {
      await navTo(page);
      await until(() => calls.queries.some((q) => pattern.test(q)), `${page} to ask for the saved month`);
    }
    expect(text()).not.toMatch(/Upload and validate|unavailable/i);
  });

  it("the Dashboard does not show the variance breakdown card", async () => {
    const calls = await boot({ withData: true });
    await runReconciliation();
    await until(() => /BC net payable/.test(document.body.textContent), "the dashboard KPIs");
    expect(text()).not.toMatch(/Why expected and actual commission differ|VARIANCE BREAKDOWN/i);
    expect(calls.queries.some((q) => /variance-breakdown/.test(q))).toBe(false);
  });

  it("the Exception Center explains each variance with a remark and says it is not an SBI rule", async () => {
    const calls = await boot({ withData: true });
    await runReconciliation();
    await navTo("Exception Center");
    await until(() => /Why commission differs/.test(document.body.textContent), "the variance remarks panel");
    await until(() => /are repeats/.test(document.body.textContent), "a remark row");
    expect(text()).toMatch(/not published SBI rules/);
    expect(calls.queries.some((q) => /variance-remarks\?/.test(q))).toBe(true);
  });

  it("Export on a saved month downloads that month's workbook and says so", async () => {
    const calls = await boot({ withData: false, history: true });
    const created = [];
    URL.createObjectURL = vi.fn(() => "blob:fake"); URL.revokeObjectURL = vi.fn();
    const clickSpy = vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(function () { created.push(this.download); });
    const select = await until(() => document.querySelector(".history-selector-label select"), "the reconciled-month selector");
    await until(() => select.querySelectorAll("option").length > 1, "the saved month in the list");
    select.value = "2026-08";
    select.dispatchEvent(new Event("change", { bubbles: true }));
    await until(() => /Viewing saved reconciliation/.test(document.body.textContent), "the saved month to open");
    click(document.querySelector('button[aria-label="Download reconciliation audit workbook"]'));
    await until(() => /Downloaded revenue_reconciliation_2026-08\.xlsx/.test(document.body.textContent), "the download message");
    expect(calls.some((c) => c === "GET /api/reconciliation/history/2026-08/export")).toBe(true);
    expect(calls.some((c) => c === "GET /api/reconciliation/export")).toBe(false);
    expect(created).toEqual(["revenue_reconciliation_2026-08.xlsx"]);
    clickSpy.mockRestore();
  });

  it("Export on the Dashboard offers a PDF report and an Excel workbook", async () => {
    const calls = await boot({ withData: true });
    await runReconciliation();
    URL.createObjectURL = vi.fn(() => "blob:fake"); URL.revokeObjectURL = vi.fn();
    const created = [];
    const clickSpy = vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(function () { created.push(this.download); });
    const exportBtn = () => [...document.querySelectorAll(".rr-export > button")].find((b) => /Export/.test(b.textContent));
    click(exportBtn());
    await until(() => document.querySelector(".rr-export-menu"), "the export menu");
    expect(document.querySelector(".rr-export-menu").textContent).toMatch(/PDF report/);
    expect(document.querySelector(".rr-export-menu").textContent).toMatch(/Excel workbook/);
    click([...document.querySelectorAll(".rr-export-menu button")].find((b) => /PDF report/.test(b.textContent)));
    await until(() => /Downloaded Revenue_Reconciliation_Report_2026-08\.pdf/.test(document.body.textContent), "the PDF download message");
    expect(calls.some((c) => c === "GET /api/reconciliation/history/current/report")).toBe(true);
    expect(document.querySelector(".rr-export-menu")).toBeNull();   // the menu closes once an option is picked
    clickSpy.mockRestore();
  });

  it("Export with nothing reconciled explains what to do instead of failing", async () => {
    const calls = await boot({ withData: false });
    await until(() => /Ready to reconcile/.test(text()), "empty-state heading");
    click(document.querySelector('button[aria-label="Download reconciliation audit workbook"]'));
    await until(() => /Nothing to export yet/.test(document.body.textContent), "the nothing-to-export message");
    expect(calls.some((c) => /\/export/.test(c))).toBe(false);
  });

  it("Repeat & Unexplained shows the counts, every tab, and downloads its workbook", async () => {
    const calls = await boot({ withData: true });
    await runReconciliation();
    URL.createObjectURL = vi.fn(() => "blob:fake"); URL.revokeObjectURL = vi.fn();
    const clickSpy = vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(() => {});
    await navTo("Repeat & Unexplained");
    await until(() => /UNEXPLAINED \(not received\)/.test(text()), "the summary counts");
    expect(text()).toMatch(/1A850001/);
    const tab = (name) => [...document.querySelectorAll(".rr-seg button")].find((b) => b.textContent === name);
    click(tab("By product"));
    await until(() => /PRODUCT WISE DIFFERENCE/.test(text()) && /TOTAL/.test(text()), "the product wise table");
    expect(text()).toMatch(/Not compared with the bank/);
    const totalRow = document.querySelector("tr.xl-total");
    expect(totalRow.textContent).toMatch(/105/);          // 100 + 5 transactions done in the two compared products
    expect(totalRow.textContent).toMatch(/20/);           // 15 + 5 NOT RECEIVED
    click(tab("Unexplained lines"));
    await until(() => /Bank paid nothing/.test(text()) && /ATM DEPOSIT/.test(text()), "the unexplained lines");
    expect(text()).not.toMatch(/PPF SSA TXN\s*-?\s*Bank paid/);   // not-in-SBI types are not unexplained
    click(tab("Repeat transactions"));
    await until(() => /REPEAT \(no commission\)/.test(text()), "the repeat transactions");
    click(tab("Not in SBI sheet"));
    await until(() => /PPF SSA TXN/.test(text()), "the not-in-SBI-sheet list");
    const dl = [...document.querySelectorAll("button")].find((b) => /Download Excel/.test(b.textContent));
    click(dl);
    await until(() => /Downloaded repeat_and_unexplained_2026-08\.xlsx/.test(document.body.textContent), "the download message");
    expect(calls.some((c) => c === "GET /api/reconciliation/unexplained/export")).toBe(true);
    expect(text()).not.toMatch(/NaN|undefined/);
    clickSpy.mockRestore();
  });

  it("the Dashboard search filters the product-wise commission table too, not only the transaction table", async () => {
    await boot({ withData: true });
    await runReconciliation();
    const rows = () => [...document.querySelectorAll("table.rr-product-table tbody tr")].map((r) => r.textContent).filter((t) => /AEPS ONUS WITHDRAWAL|RURAL COMMISSION|PENALTY FOR CSP/.test(t));
    await until(() => rows().length === 3, "all three product rows");
    const box = document.querySelector('input[placeholder="Search CSP or transaction type"]');
    expect(box).toBeTruthy();
    const setValue = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value").set;
    setValue.call(box, "rural"); box.dispatchEvent(new Event("input", { bubbles: true }));
    await until(() => rows().length === 1 && /RURAL COMMISSION/.test(rows()[0]), "only the matching product row");
    // The totals above the table are for the whole month and must not change with the search.
    expect(text()).toMatch(/Total BC commission/);
    setValue.call(box, "zzz-no-such-product"); box.dispatchEvent(new Event("input", { bubbles: true }));
    await until(() => /No product matches the search/.test(text()), "the no-match message");
    setValue.call(box, ""); box.dispatchEvent(new Event("input", { bubbles: true }));
    await until(() => rows().length === 3, "all rows back after clearing the search");
  }, 40000);

  it("every Dashboard button can be clicked without breaking the page", async () => {
    await boot({ withData: true });
    await runReconciliation();
    URL.createObjectURL = vi.fn(() => "blob:fake"); URL.revokeObjectURL = vi.fn();
    const clickSpy = vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(() => {});
    window.alert = vi.fn(); window.confirm = vi.fn(() => false);
    const errors = [];
    const onError = (e) => errors.push(e.message || String(e));
    window.addEventListener("error", onError);
    const labelOf = (b) => (b.getAttribute("aria-label") || b.textContent || "").trim();
    const labels = [...new Set([...main().querySelectorAll("button:not([disabled])")].map(labelOf).filter(Boolean))];
    expect(labels.length).toBeGreaterThan(3);
    for (const label of labels) {
      const b = [...main().querySelectorAll("button:not([disabled])")].find((x) => labelOf(x) === label);
      if (!b) continue;   // an earlier click changed the page; the page itself is covered by the sidebar test
      click(b);
      await sleep(150);
      expect(document.body.textContent, `after clicking "${label}"`).not.toMatch(/could not render/i);
      if (!/Financial control tower/.test(text())) await navTo("Dashboard");
    }
    window.removeEventListener("error", onError);
    expect(errors).toEqual([]);
    clickSpy.mockRestore();
  }, 60000);

  it("every sidebar page renders without the error screen", async () => {
    await boot({ withData: true });
    await runReconciliation();
    const names = [...new Set([...document.querySelectorAll("nav *, aside *")]
      .filter((e) => e.children.length === 0 && e.textContent.trim().length > 2 && e.textContent.trim().length < 40)
      .map((e) => e.textContent.trim()))].filter((n) => !["CONTROL CENTER", "OPERATIONS"].includes(n));
    expect(names.length).toBeGreaterThanOrEqual(10);
    for (const n of names) {
      await navTo(n);
      expect(document.body.textContent, `page ${n}`).not.toMatch(/could not render/i);
    }
  }, 60000);

  it("lets an administrator reset a forgotten password and shows the one-time password", async () => {
    await boot({ withData: true });
    click(await until(() => document.querySelector(".user-chip"), "user menu button"));
    click(await until(() => [...document.querySelectorAll("[role=menuitem]")].find((b) => /Change \/ reset password/.test(b.textContent)), "password menu item"));
    const dialog = await until(() => document.querySelector("[role=dialog]"), "password dialog");
    click([...dialog.querySelectorAll("button")].find((b) => /Reset a user/.test(b.textContent)));
    const select = await until(() => dialog.querySelector("select option[value=u2]") && dialog.querySelector("select"), "user list");
    const setter = Object.getOwnPropertyDescriptor(HTMLSelectElement.prototype, "value").set;
    setter.call(select, "u2");
    select.dispatchEvent(new Event("change", { bubbles: true }));
    const submit = await until(() => [...dialog.querySelectorAll("button")].find((b) => b.type === "submit" && !b.disabled), "enabled reset button");
    submit.form.requestSubmit();
    await until(() => /Temp-Pass-ABC123xyz/.test(dialog.textContent), "the temporary password");
  }, 60000);

  describe("data upload", () => {
    const pickFile = async (cardTitle) => {
      await navTo("Data Upload");
      const card = await until(() => [...document.querySelectorAll(".card, .upload-card, section, div")].filter((c) => c.querySelector("input[type=file]") && c.textContent.includes(cardTitle))
        .sort((a, b) => a.textContent.length - b.textContent.length)[0], `${cardTitle} upload card`);
      const input = card.querySelector("input[type=file]");
      const file = new File(["a,b", "1,2"].map((l) => l + String.fromCharCode(10)), "mATM test.csv", { type: "text/csv" });
      Object.defineProperty(input, "files", { value: [file], configurable: true });
      input.dispatchEvent(new Event("change", { bubbles: true }));
      const btn = await until(() => [...card.querySelectorAll("button")].find((b) => /Upload & Validate/.test(b.textContent)), "Upload & Validate button");
      click(btn);
      return card;
    };

    it("shows the upload cards for every source", async () => {
      await boot({ withData: false });
      await navTo("Data Upload");
      await until(() => document.querySelectorAll("input[type=file]").length >= 8, "the upload cards");
      expect(text()).toMatch(/m-ATM Cash Transaction Incentive/);
    });

    it("numbers the upload cards 1, 2, 3 ... in order, never repeating a number", async () => {
      await boot({ withData: false });
      await navTo("Data Upload");
      await until(() => document.querySelectorAll("input[type=file]").length >= 8, "the upload cards");
      const numbers = [...document.querySelectorAll(".upload-grid h3, .upload-grid h4, .upload-grid strong")]
        .map((el) => /^(\d+)\.\s/.exec(el.textContent.trim())).filter(Boolean).map((m) => Number(m[1]));
      expect(numbers.length).toBeGreaterThanOrEqual(8);
      expect(numbers).toEqual(numbers.map((_, i) => i + 1));
    });

    it("accepts a file and shows the validation result", async () => {
      await boot({ withData: false, upload: "ok" });
      await pickFile("m-ATM Cash Transaction Incentive");
      await until(() => /5 rows|validated|saved|Uploaded/i.test(text()), "the success message");
      expect(text()).not.toMatch(/Upload failed/);
    });

    it("explains clearly when the backend is not reachable (the error users saw)", async () => {
      await boot({ withData: false, upload: "down" });
      await pickFile("m-ATM Cash Transaction Incentive");
      await until(() => /Cannot connect to the Revenue Reconciliation backend/.test(text()), "the friendly connection message");
      expect(text()).toMatch(/Upload failed/);
    });
  });
});
