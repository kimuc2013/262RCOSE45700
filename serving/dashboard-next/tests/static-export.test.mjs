import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync, readdirSync, existsSync } from "node:fs";
import { createHash } from "node:crypto";
import { resolve } from "node:path";
const root = resolve("../src/academic_mcp/dashboard_assets/next");
test("export includes actual Next bootstrap and all referenced JavaScript and CSS files", () => {
  const html = readFileSync(root + "/index.html", "utf8");
  assert.match(html, /data-dashboard-framework="next-static-arc"/);
  assert.doesNotMatch(html, /KURequestAPI|KUCharts|KUConsole|__LOCAL_MODE__/);
  const urls = [
    ...html.matchAll(/(?:src|href)="(\/ops\/_next\/[^"?]+)[^"]*"/g),
  ].map((m) => m[1]);
  assert.ok(urls.length > 2);
  for (const url of urls)
    assert.ok(existsSync(root + url.slice("/ops".length)), url);
});
test("built export matches tracked application source, without credentials or a Next server", () => {
  const hash = createHash("sha256");
  function walk(path) {
    for (const e of readdirSync(path, { withFileTypes: true }).sort((a, b) =>
      a.name.localeCompare(b.name),
    )) {
      const f = path + "/" + e.name;
      if (e.isDirectory()) walk(f);
      else {
        hash.update(f);
        hash.update(readFileSync(f));
      }
    }
  }
  walk("src");
  for (const p of [
    "next.config.mjs",
    "package-lock.json",
    "postcss.config.mjs",
  ])
    hash.update(readFileSync(p));
  const manifest = JSON.parse(readFileSync(root + "/build.json", "utf8"));
  assert.equal(manifest.source_sha256, hash.digest("hex"));
  assert.equal(manifest.framework, "next-static-arc");
  const api = readFileSync("src/lib/api.ts", "utf8");
  assert.match(api, /cache:\s*["']no-store["']/);
  assert.doesNotMatch(api, /process\.env|localStorage|sessionStorage/);
  assert.match(readFileSync("next.config.mjs", "utf8"), /output:\s*["']export["']/);
  assert.ok(!existsSync(root + "/server.js"));
});
