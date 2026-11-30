// Read-only load test with k6 (https://k6.io):
//   k6 run -e BASE=https://eko.example.com -e EMAIL=viewer@example.com -e PASSWORD=... tools/loadtest.js
// Each virtual user signs in once, then reads the pages people use most. It never uploads or runs anything.
// Use a "viewer" account. Sign-in is rate limited (10 per minute per address), so keep the user count modest
// or run it from the server itself.
import http from "k6/http";
import { check, sleep } from "k6";

export const options = {
  stages: [
    { duration: "30s", target: 5 },
    { duration: "2m", target: 10 },
    { duration: "30s", target: 0 },
  ],
  thresholds: {
    http_req_failed: ["rate<0.01"],
    http_req_duration: ["p(95)<2000"],
  },
};

const BASE = __ENV.BASE || "http://127.0.0.1:8080";
const PAGES = ["/ready", "/api/dashboard/summary", "/api/reconciliation/csp", "/api/reconciliation/transaction-type", "/api/reconciliation/exceptions", "/api/reconciliation/history"];

export default function () {
  if (__ITER === 0) {
    const r = http.post(`${BASE}/api/auth/login`, JSON.stringify({ email: __ENV.EMAIL, password: __ENV.PASSWORD }), { headers: { "Content-Type": "application/json" } });
    check(r, { "signed in": (x) => x.status === 200 });
  }
  for (const path of PAGES) {
    const r = http.get(`${BASE}${path}`);
    check(r, { [`${path} 200`]: (x) => x.status === 200 });
    sleep(0.5);
  }
}
