// First-load JS budget (SEED W3, revised 2026-12-18): for each page, the gzipped size of
// every script the HTML loads, split into the framework (React + Next.js runtime, listed in
// .next/build-manifest.json) and our own code (everything else). Fails (exit 1) if a page
// is over either cap. The framework alone is ~165 KB on Next 16, so the useful guard is the
// own-code cap. Starts `next start` itself unless a base URL is given:
//   npm run budget            |   node scripts/js-budget.mjs http://host:port
import { spawn } from "node:child_process";
import { readFileSync } from "node:fs";
import { gzipSync } from "node:zlib";

const TOTAL_KB = 200; // SEED - validate (W3): all first-load JS
const OWN_KB = 40; // SEED - validate (W3): our code on top of the framework

const manifest = JSON.parse(readFileSync(".next/build-manifest.json", "utf8"));
const framework = new Set([...manifest.polyfillFiles, ...manifest.rootMainFiles].map((f) => "/_next/" + f));
const PAGES = ["/", "/login", "/signup", "/garage", "/cars/new", "/cars/00000000-0000-0000-0000-000000000000", "/cars/00000000-0000-0000-0000-000000000000/maintenance", "/cars/00000000-0000-0000-0000-000000000000/alerts", "/cars/00000000-0000-0000-0000-000000000000/reports", "/settings", "/admin"];

let base = process.argv[2];
let server;
if (!base) {
  const port = 3019;
  base = `http://localhost:${port}`;
  try {
    await fetch(base + "/");
    throw new Error(`port ${port} is already in use: stop that server first`);
  } catch (e) {
    if (String(e.message).includes("already in use")) throw e;
  }
  server = spawn("npx", ["next", "start", "--port", String(port)], { shell: true, stdio: "ignore" });
  for (let i = 0; ; i++) {
    try {
      if ((await fetch(base + "/")).ok) break;
    } catch {}
    if (i > 60) throw new Error("next start didn't come up");
    await new Promise((r) => setTimeout(r, 500));
  }
}

const sizes = new Map();
async function gz(src) {
  if (!sizes.has(src)) {
    const res = await fetch(new URL(src, base));
    if (!res.ok) throw new Error(`${src}: HTTP ${res.status} (stale server or build?)`);
    const buf = Buffer.from(await res.arrayBuffer());
    sizes.set(src, gzipSync(buf, { level: 9 }).length);
  }
  return sizes.get(src);
}

let failed = false;
try {
  for (const page of PAGES) {
    const html = await (await fetch(base + page)).text();
    const srcs = [...new Set([...html.matchAll(/<script[^>]+src="([^"]+\.js[^"]*)"/g)].map((m) => m[1]))];
    let total = 0;
    let own = 0;
    for (const s of srcs) {
      const n = await gz(s);
      total += n;
      if (!framework.has(new URL(s, base).pathname)) own += n;
    }
    const [t, o] = [total / 1024, own / 1024];
    const ok = t <= TOTAL_KB && o <= OWN_KB;
    failed ||= !ok;
    console.log(
      `${ok ? "PASS" : "FAIL"} ${page.padEnd(8)} total ${t.toFixed(1).padStart(6)} KB (cap ${TOTAL_KB})` +
        `  own code ${o.toFixed(1).padStart(5)} KB (cap ${OWN_KB})  framework ${(t - o).toFixed(1)} KB`,
    );
  }
} finally {
  if (server) {
    if (process.platform === "win32") {
      await new Promise((r) => spawn("taskkill", ["/pid", String(server.pid), "/T", "/F"], { stdio: "ignore" }).on("exit", r));
    } else server.kill();
  }
}
process.exit(failed ? 1 : 0);
