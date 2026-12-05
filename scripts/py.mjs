// Run the virtualenv's Python: node scripts/py.mjs <cwd-relative-to-root> <args...>
import { spawnSync } from "node:child_process";
import { join } from "node:path";
import { ROOT, PY, requireVenv } from "./common.mjs";

requireVenv();
const [cwd, ...args] = process.argv.slice(2);
const r = spawnSync(PY, args, { cwd: join(ROOT, cwd), stdio: "inherit" });
process.exit(r.status ?? 1);
