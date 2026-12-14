// A tiny in-memory stand-in for the API. All values are synthetic: no real CSP, amount or bank figure appears in the repository.
const ok = (body, status = 200) => ({
  ok: status < 400, status, headers: { get: () => "application/json" },
  json: async () => body, text: async () => JSON.stringify(body), clone() { return this; },
});

export const summary = {
  successful_transactions: 1200, total_successful_transactions: 1200, transaction_amount: 5000000,
  matched_groups: 60, count_matched_groups: 60, count_mismatch_groups: 20, count_control_groups: 80, reconciliation_groups_compared: 100,
  missing_commission_groups: 3, unexplained_transactions: 25, unexplained_paid_less: 20, unexplained_paid_nothing: 5, unexplained_repeats: 30, missing_commission_claim_amount: 528.25, missing_commission_claim_transactions: 67, count_bc_lower_groups: 15, count_bc_lower_transactions: 120, count_bc_higher_groups: 5, count_bc_higher_transactions: 9, rate_master_missing_groups: 2, unmapped_groups: 1, bc_only_transaction_groups: 0, shortfall_groups: 5, excess_groups: 2,
  reconciliation_rate: 75, count_match_rate: 75, financial_match_rate: 70,
  expected_commission_comparable: 100000, verified_expected_commission: 100000, actual_comparable_commission: 98000, comparable_variance: 2000,
  bc_reported_gross_commission: 110000, bc_report_total_commission: 110000, penalty_amount: 2000,
  penalty_assessment: { amount: 2000, rows: 2, status: "Calculated from BC source", source: "BC.xlsx", is_verified: true,
    sheet_reconciliation: { sheet_csp_count: 2, deducted_csp_count: 2, sheet_amount: 2000, deducted_amount: 2000, difference: 0, matched_csps: 2, mismatched_csps: 0, status: "MATCHED", rows: [] } },
  upload_sources: {}, product_wise_commission: [
    { product: "AEPS ONUS WITHDRAWAL", commission: 5000, share_pct: 50, is_penalty: false },
    { product: "RURAL COMMISSION", commission: 3000, share_pct: 30, is_penalty: false },
    { product: "PENALTY FOR CSP INACTIVITY", commission: -2000, share_pct: -20, is_penalty: true }],
  bc_product_coverage: { total: 6, with_data: 1, monthly_control: 2, data_not_available: 3, data_not_available_commission: 3219440.12, products: [
    { product: "PMSBY", status: "RECONCILED", remark: "", bc_count: 5347, bc_commission: 5347, csp_count: 409 },
    { product: "AVERAGE BALANCE MAINTENANCE", status: "DATA_NOT_AVAILABLE", remark: "Transaction data not available", bc_count: 1779558.42, bc_commission: 3219414.12, csp_count: 326 },
    { product: "STDR OPEN", status: "DATA_NOT_AVAILABLE", remark: "Transaction data not available", bc_count: 18, bc_commission: 810, csp_count: 12 },
    { product: "PERSONAL LOAN LEAD GENERATION", status: "MONTHLY_CONTROL", remark: "", bc_count: 2, bc_commission: 1180, csp_count: 2 },
    { product: "P SEGMENT GOLD LOAN LEAD GENERATION", status: "MONTHLY_CONTROL", remark: "", bc_count: 1, bc_commission: 118, csp_count: 1 },
    { product: "NEFT", status: "DATA_NOT_AVAILABLE", remark: "Transaction data not available", bc_count: 5, bc_commission: 26, csp_count: 1 },
  ] }, settlement_rule_coverage: 95, rate_rule_coverage: 98,
};
export const cspRows = [1, 2, 3].map((n) => ({
  csp_id: `1A85000${n}`, successful_transactions: 100 * n, transaction_amount: 100000 * n, report_base: 100 * n,
  expected_commission: 1000 * n, verified_expected_commission: 1000 * n, actual_commission: 990 * n, variance: 10 * n, financial_gap: 10 * n,
  count_variance: 0, exception_groups: 0,
}));
const t = (type, tx, base, exp, act) => ({
  transaction_type: type, mapping_confidence: "EXACT", expected_calculation_status: "CALCULATED", successful_transactions: tx, transaction_amount: tx * 100,
  report_base: base, bc_report_base_overlap: base, bc_report_base_total: base, expected_commission: exp, verified_expected_commission: exp,
  actual_commission: act, financial_gap: exp - act, variance: exp - act, count_variance: tx - base,
});
export const typeRows = [t("CASH WITHDRAWAL", 500, 500, 5000, 5000), t("MONEY TRANSFER", 400, 380, 4000, 3800), t("RD OPEN", 2, 2, 20, 20), t("STDR OPEN", 0, 18, null, 810),
  { ...t("PPF SSA TXN", 119, 0, null, null), bc_report_base_total: null, bc_report_commission_total: null, bc_report_base_overlap: null, report_base: null, mapping_confidence: "UNMAPPED" }];
export const exceptionRows = [{
  csp_id: "1A850001", transaction_type: "MONEY TRANSFER", reconciliation_status: "SOURCE_COUNT_DIFFERENCE", successful_transactions: 400,
  count_variance: 20, variance: 200, root_cause: "Count differs", recommended_action: "Review", severity: "Medium", investigation_status: "INVESTIGATE",
}];

export function installFakeBackend({ withData = true, upload = "ok", history = false } = {}) {
  const calls = [];
  calls.queries = [];
  let ran = false;
  window.fetch = globalThis.fetch = async (url, opts = {}) => {
    const path = String(url).replace(/^https?:\/\/[^/]+/, "").split("?")[0];
    const method = (opts.method || "GET").toUpperCase();
    calls.push(`${method} ${path}`);
    calls.queries.push(String(url).replace(/^https?:\/\/[^/]+/, ""));
    if (method === "POST" && path.startsWith("/api/upload/")) {
      if (upload === "down") throw new TypeError("Failed to fetch");
      return ok({ file_type: "matm_incentive", saved: true, validation: { valid: true, rows: 5 } });
    }
    if (path === "/api/auth/session") return ok({ signed_in: true, user: { email: "tester@example.invalid", role: "super_admin" }, csrf_token: "t" });
    if (path === "/api/auth/users") return ok({ items: [{ id: "u2", email: "forgot@example.invalid", role: "operator", active: true }] });
    if (method === "POST" && path === "/api/auth/users/u2/reset-password") return ok({ id: "u2", email: "forgot@example.invalid", sessions_revoked: true, temporary_password: "Temp-Pass-ABC123xyz" });
    if (path === "/api/workspace/clear-current-data") return ok({ status: "cleared" });
    if (path === "/api/reconciliation/history") return ok(history ? { periods: [{ period_key: "2026-08", period_label: "August 2026", saved_at: "2026-09-01", restorable: true }], count: 1 } : { periods: [], count: 0 });
    if (path === "/api/reconciliation/history/2026-08") return ok({ period_label: "August 2026", saved_at: "2026-09-01", summary: { upload_sources: {} }, csp: [], csp_type: [], transaction_types: [], exceptions: [], supplemental: {} });
    if (path === "/api/reconciliation/history/2026-08/export" || path === "/api/reconciliation/export" || path === "/api/reconciliation/unexplained/export") {
      if (path === "/api/reconciliation/export" && !withData) return ok({ detail: "Upload both source files first." }, 400);
      const name = path.includes("unexplained") ? "repeat_and_unexplained_2026-08.xlsx" : path.includes("history") ? "revenue_reconciliation_2026-08.xlsx" : "revenue_reconciliation_report.xlsx";
      return { ok: true, status: 200, headers: { get: (h) => /disposition/i.test(h) ? `attachment; filename="${name}"` : "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet" },
        blob: async () => new Blob(["PK fake workbook"], { type: "application/octet-stream" }), json: async () => ({}), clone() { return this; } };
    }
    if (/^\/api\/reconciliation\/history\/(current|2026-08)\/report$/.test(path)) {
      const name = path.includes("current") ? "Revenue_Reconciliation_Report_2026-08.pdf" : "Revenue_Reconciliation_Report_2026-08.pdf";
      return { ok: true, status: 200, headers: { get: (h) => /disposition/i.test(h) ? `attachment; filename="${name}"` : "application/pdf" },
        blob: async () => new Blob(["%PDF fake"], { type: "application/octet-stream" }), json: async () => ({}), clone() { return this; } };
    }
    if (path === "/api/reconciliation/unexplained") return ok({
      summary: { transactions: 1200, repeats: 30, payable: 1170, unexplained: 25, paid_less: 20, paid_nothing: 5, not_in_bank_sheet: 7, bank_paid_more: 3,
        unexplained_lines: 2, unexplained_csps: 2, not_in_bank_sheet_types: ["PPF SSA TXN"] },
      csp: [{ csp_id: "1A850001", repeats: 20, paid_less: 15, paid_nothing: 5, unexplained: 20, not_in_bank_sheet: 7 }, { csp_id: "1A850002", repeats: 10, paid_less: 5, paid_nothing: 0, unexplained: 5, not_in_bank_sheet: 0 }],
      product: [
        { transaction_type: "MONEY TRANSFER", compared: true, successful: 100, repeats: 10, payable: 90, bank_paid: 75, not_received: 15, bank_paid_more: 0, net: 15, csps_short: 1 },
        { transaction_type: "ATM DEPOSIT", compared: true, successful: 5, repeats: 0, payable: 5, bank_paid: 0, not_received: 5, bank_paid_more: 0, net: 5, csps_short: 1 },
        { transaction_type: "PPF SSA TXN", compared: false, successful: 7, repeats: 0, payable: 7, bank_paid: 0, not_received: 0, bank_paid_more: 0, net: 0, csps_short: 0 },
      ],
      lines: [
        { csp_id: "1A850001", transaction_type: "MONEY TRANSFER", bank_type: "MONEY TRANSFER", successful: 100, repeats: 10, payable: 90, bank_paid: 75, not_received: 15, bank_paid_more: 0, status: "PAID_LESS", status_label: "Bank paid less" },
        { csp_id: "1A850001", transaction_type: "ATM DEPOSIT", bank_type: "MATM ONUS DEPOSIT", successful: 5, repeats: 0, payable: 5, bank_paid: null, not_received: 5, bank_paid_more: 0, status: "PAID_NOTHING", status_label: "Bank paid nothing" },
        { csp_id: "1A850001", transaction_type: "PPF SSA TXN", bank_type: null, successful: 7, repeats: 0, payable: 7, bank_paid: null, not_received: 0, bank_paid_more: 0, status: "NOT_IN_BANK_SHEET", status_label: "Not in SBI sheet" },
      ],
      note: "The bank's commission report gives only a count per CSP and transaction type.", rule: "Repeat = same CSP, same product, same customer account, same day." });
    if (path === "/api/reconciliation/unexplained/repeats") return ok({ total: 2, offset: 0, limit: 100, rows: [
      { group_no: 1, csp_id: "1A850001", transaction_type: "MONEY TRANSFER", role: "First (commission paid)", repeat: false, customer_account: "XXXXXX1234", transaction_date: "05-08-2026 10:00:00 AM", transaction_id: "R1", amount: 1000, day_amount: 3000, day_count: 2 },
      { group_no: 1, csp_id: "1A850001", transaction_type: "MONEY TRANSFER", role: "REPEAT (no commission)", repeat: true, customer_account: "XXXXXX1234", transaction_date: "05-08-2026 11:00:00 AM", transaction_id: "R2", amount: 2000, day_amount: 3000, day_count: 2 }] });
    if (path.startsWith("/api/source-data/")) return ok({ kind: "transactions", filename: "Success Aug.xlsx", sheet_name: "Sheet1", period_start: "2026-08-01", period_end: "2026-08-31", total_rows: 1, filtered_rows: 1, columns: ["CSP Code"], rows: [{ __row_number: 2, "CSP Code": "1A850001" }] });
    if (path === "/api/reconciliation/run") { ran = true; return ok({ run_id: "run-1", month_saved: { saved: true, sources_saved_to_database: true } }); }
    if (path === "/api/version") return ok({ version: "test" });
    if (path === "/api/reconciliation/time" && /period_key=/.test(String(url))) return ok([]);   // a saved month is served from its own stored upload
    if (!withData && path.startsWith("/api/reconciliation")) return ok({ detail: "Upload both source files first." }, 400);
    if (path === "/api/dashboard/summary") return withData ? ok(summary) : ok({ detail: "Upload both source files first." }, 400);
    if (path === "/api/reconciliation/csp") return ok(cspRows);
    if (path === "/api/reconciliation/transaction-type") return ok(typeRows);
    if (path === "/api/reconciliation/exceptions") return ok(exceptionRows);
    if (path === "/api/reconciliation/status") return ok({ ready_to_run: withData, sources_ready: withData, reconciliation_cached: withData && ran, transactions: !!withData, commission: !!withData });
    if (path.startsWith("/api/audit/")) return ok({ detail: "No completed reconciliation run is recorded yet." }, 404);
    if (path === "/api/reconciliation/variance-remarks") return ok({ summary: { groups: 1, by_reason: [{ reason_code: "BC_LOWER_PARTLY_EXPLAINED", groups: 1, count_gap: 10, gap_amount: 90, explained_amount: 40 }] }, total: 1, rows: [{ csp_id: "1A850001", transaction_type: "MONEY TRANSFER", count_gap: 10, repeat_txns: 4, unexplained_txns: 6, gap_amount: 90, remark: "BC paid 10 fewer MONEY TRANSFER transactions. 4 are repeats." }], note: "Probable reasons derived from patterns in the transaction file. They are not published SBI rules." });
    if (path === "/api/reconciliation/variance-breakdown") return ok({
      net_variance: 95, shortfall: 100, excess: 5, buckets_total: 95, missing_commission_lines: 3,
      buckets: [
        { code: "PROBABLE_REPEATS", label: "Repeats (same customer, same CSP, same day)", amount: 40, share_of_shortfall_pct: 40 },
        { code: "UNEXPLAINED", label: "Bank paid fewer - reason not known yet", amount: 60, share_of_shortfall_pct: 60 },
        { code: "BANK_PAID_MORE_ACCOUNT_OPENING", label: "Bank paid more account openings", amount: -5, share_of_shortfall_pct: null }],
      transactions: { our_successful: 1200, bank_paid: 1190, not_paid: 10, probable_repeats: 4, unexplained: 6, bank_paid_more: 1, repeat_share_pct: 40, not_paid_no_money_gap: 2, groups_bank_paid_fewer: 1, groups_bank_paid_more: 1 },
      by_type: [{ transaction_type: "MONEY TRANSFER", our_txns: 100, bank_paid: 90, not_paid: 10, probable_repeats: 4, unexplained: 6, bank_paid_more: 0, not_paid_no_money_gap: 0, repeat_share_pct: 40, gap: 100, repeats_amount: 40, unexplained_amount: 60, count_is_derived: false }],
      required_data: [{ item: "Bank paid-transaction reference list for the month", source: "SBI", status: "Not received", why: "Names each unpaid transaction." }],
      rule_note: "Repeat = same CSP, same customer account, same day. Not a published SBI rule." });
    if (path === "/api/operational/transactions") return ok({ rows: [], total: 0 });
    if (path === "/api/reconciliation/time") return ok([]);
    if (path === "/api/processing/mapping") return ok([]);
    if (path === "/api/processing/summary") return ok({ success_rate: 99, mapped_transaction_type_rate: 98, non_successful_rows: 0, unmapped_transaction_type_rows: 0, total_rows: 1200, successful_rows: 1200 });
    return ok({ available: false, rows: [], summary: {} });
  };
  return calls;
}
