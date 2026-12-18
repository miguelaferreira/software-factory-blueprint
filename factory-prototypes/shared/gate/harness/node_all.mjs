// The factory test command for a node:test repository in the agent's cell (0021, 0043): every test file below the
// working directory, one process each, started exactly as G2 starts them (0046). No arguments, no dependencies.
import { spawnSync } from "node:child_process";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const here = path.dirname(fileURLToPath(import.meta.url));
const SKIP = new Set(["node_modules", ".git"]);
const TEST = /\.(test|spec)\.(ts|mts|cts|js|mjs|cjs)$/;

function find(folder, found = []) {
  for (const entry of fs.readdirSync(folder, { withFileTypes: true }).sort((a, b) => a.name.localeCompare(b.name))) {
    if (entry.isDirectory() && !SKIP.has(entry.name) && !entry.name.startsWith(".")) find(path.join(folder, entry.name), found);
    else if (entry.isFile() && TEST.test(entry.name)) found.push(path.relative(process.cwd(), path.join(folder, entry.name)));
  }
  return found;
}

const files = find(process.cwd());
const failed = files.filter((file) => {
  const args = ["--experimental-strip-types", "--disable-warning=ExperimentalWarning", "--import", `${here}/node_preload.mjs`,
    `--test-reporter=${here}/node_reporter.mjs`, "--test-reporter-destination=stdout", file];
  return spawnSync(process.execPath, args, { stdio: ["ignore", "inherit", "inherit"] }).status !== 0;
});
console.log(`Ran ${files.length} test files: ${files.length && !failed.length ? "OK" : `FAILED ${failed.join(" ")}`}`);
process.exit(files.length && !failed.length ? 0 : 1);
