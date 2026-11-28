// Build check (DDR-5; Requirements 16.3, 25.5): dist must not reference remote font hosts
// and must contain bundled woff2 files.
import { readdirSync, readFileSync, statSync, existsSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const here = path.dirname(fileURLToPath(import.meta.url));
const dist = path.resolve(here, "..", "dist");
const FORBIDDEN = ["https://fonts.", "fonts.googleapis", "fonts.gstatic"];

if (!existsSync(dist)) {
  console.error(`FAIL: ${dist} does not exist. Build the frontend first.`);
  process.exit(1);
}

function walk(dir) {
  const out = [];
  for (const name of readdirSync(dir)) {
    const full = path.join(dir, name);
    if (statSync(full).isDirectory()) out.push(...walk(full));
    else out.push(full);
  }
  return out;
}

const files = walk(dist);
const offenders = [];
for (const file of files) {
  const text = readFileSync(file).toString("latin1");
  const hits = FORBIDDEN.filter((needle) => text.includes(needle));
  if (hits.length > 0) offenders.push(`${path.relative(dist, file)}: ${hits.join(", ")}`);
}

const woff2Dir = path.join(dist, "assets");
const woff2 = existsSync(woff2Dir) ? readdirSync(woff2Dir).filter((n) => n.endsWith(".woff2")) : [];

console.log(`Scanned ${files.length} files under ${dist}`);
console.log(`woff2 files in dist/assets: ${woff2.length}`);
for (const n of woff2) console.log(`  ${n}`);

let failed = false;
if (offenders.length > 0) {
  failed = true;
  console.error("FAIL: remote font references found:");
  for (const o of offenders) console.error(`  ${o}`);
}
if (woff2.length === 0) {
  failed = true;
  console.error("FAIL: no woff2 files in dist/assets.");
}
if (failed) process.exit(1);
console.log("OK: no remote font references; woff2 files bundled.");
