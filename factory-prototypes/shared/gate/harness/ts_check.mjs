// Is a TypeScript file syntactically valid? Strip the types as Node's own loader does, then parse as a module.
import { spawnSync } from "node:child_process";
import fs from "node:fs";
import { stripTypeScriptTypes } from "node:module";
import os from "node:os";
import path from "node:path";

const file = process.argv[2] ?? "";
let code;
try {
  code = stripTypeScriptTypes(fs.readFileSync(file, "utf8"));
} catch (error) {
  process.stderr.write(`${error}\n`);
  process.exit(1);
}
const out = path.join(fs.mkdtempSync(path.join(os.tmpdir(), "check-")), "file.mjs");
fs.writeFileSync(out, code);
const result = spawnSync(process.execPath, ["--check", out], { stdio: ["ignore", "ignore", "inherit"] });
process.exit(result.status ?? 1);
