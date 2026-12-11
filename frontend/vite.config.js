import fs from "node:fs";
import path from "node:path";
import { defineConfig } from "vite";

// HTTPS for the dev server when EKO_HTTPS=true (environment or backend/.env); same certificate as the backend.
function flag(name) {
  if (process.env[name] !== undefined) return /^(1|true|yes|on)$/i.test(process.env[name]);
  try {
    const text = fs.readFileSync(path.resolve(__dirname, "../backend/.env"), "utf8");
    const m = text.match(new RegExp(`^\s*${name}\s*=\s*(\S+)`, "mi"));
    return !!m && /^(1|true|yes|on)$/i.test(m[1]);
  } catch (_) { return false; }
}

const certDir = path.resolve(__dirname, "../backend/data/certs");
const https = flag("EKO_HTTPS") && fs.existsSync(path.join(certDir, "eko-local.crt"))
  ? { cert: fs.readFileSync(path.join(certDir, "eko-local.crt")), key: fs.readFileSync(path.join(certDir, "eko-local.key")) }
  : undefined;

// es2019 + safari14: older Safari lacks regex lookbehind, ?? etc.; esbuild transpiles the syntax down.
export default defineConfig({
  server: { https },
  build: {
    target: ["es2019", "safari14"],
    // Libraries change rarely, so they are separate files the browser keeps cached across releases.
    rollupOptions: { output: { manualChunks(id) {
      if (!id.includes("node_modules")) return undefined;
      if (/node_modules[\\/](recharts|d3-[^\\/]+|victory-vendor|recharts-scale|decimal\.js-light|internmap|eventemitter3|react-smooth|react-transition-group|fast-equals|lodash[^\\/]*|clsx|tiny-invariant)[\\/]/.test(id)) return "charts";
      if (/node_modules[\\/]lucide-react[\\/]/.test(id)) return "icons";
      if (/node_modules[\\/](react|react-dom|scheduler)[\\/]/.test(id)) return "react";
      return "vendor";
    } } },
  },
  // Frontend smoke tests (npm test): the real app is rendered in jsdom against a synthetic in-memory API.
  test: { environment: "jsdom", setupFiles: ["./vitest.setup.js"], include: ["tests/**/*.test.{js,jsx}"], testTimeout: 20000 },
});
