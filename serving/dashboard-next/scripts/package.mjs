import {
  cpSync,
  mkdirSync,
  readdirSync,
  readFileSync,
  rmSync,
  writeFileSync,
} from "node:fs";
import { createHash } from "node:crypto";
import { resolve } from "node:path";
const target = resolve("../src/academic_mcp/dashboard_assets/next");
if (!readFileSync("out/index.html", "utf8").includes("/ops/_next/"))
  throw Error("Missing basePath static export");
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
for (const p of ["next.config.mjs", "package-lock.json", "postcss.config.mjs"])
  hash.update(readFileSync(p));
rmSync(target, { recursive: true, force: true });
mkdirSync(target, { recursive: true });
for (const license of ["LICENSE-ARC.txt", "SHADCN_LICENSE.md"]) cpSync(license, "out/" + license);
cpSync("out", target, { recursive: true });
cpSync("LICENSE-ARC.txt", target + "/LICENSE-ARC.txt");
writeFileSync(
  target + "/build.json",
  JSON.stringify(
    {
      framework: "next-static-arc",
      source_sha256: hash.digest("hex"),
      base_path: "/ops",
      api_path: "/ops/api",
      contains_credentials: false,
    },
    null,
    2,
  ) + "\n",
);
console.log("Packaged Next.js export:", target);
