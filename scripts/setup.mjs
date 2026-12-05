// npm run setup: create .venv, install Python + frontend deps, copy .env, generate data and train the models.
import { spawnSync } from "node:child_process";
import { copyFileSync, existsSync } from "node:fs";
import { join } from "node:path";
import { ROOT, PY } from "./common.mjs";

function run(cmd, args, opts = {}) {
  console.log(`\n> ${cmd} ${args.join(" ")}`);
  const r = spawnSync(cmd, args, { cwd: ROOT, stdio: "inherit", shell: process.platform === "win32", ...opts });
  if (r.status !== 0) { console.error(`Step failed: ${cmd} ${args.join(" ")}`); process.exit(r.status ?? 1); }
}

const sysPython = process.platform === "win32" ? "py" : "python3";
if (!existsSync(PY)) run(sysPython, ["-3", "-m", "venv", ".venv"].filter((a) => process.platform === "win32" || a !== "-3"));
run(PY, ["-m", "pip", "install", "--upgrade", "pip"]);
run(PY, ["-m", "pip", "install", "-r", "requirements.txt"]);
run("npm", ["install", "--no-audit", "--no-fund"], { cwd: join(ROOT, "frontend") });
if (!existsSync(join(ROOT, ".env"))) { copyFileSync(join(ROOT, ".env.example"), join(ROOT, ".env")); console.log("\nCreated .env from .env.example"); }
run(PY, ["ml/generate_data.py"]);
run(PY, ["ml/train.py"]);
console.log("\nSetup done. Start everything with:  npm run dev");
