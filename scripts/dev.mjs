// npm run dev: start Prism (:4010), wallet mock (:4020), CNSS mock (:4030), backend (:8000), frontend (:5173).
import { spawn } from "node:child_process";
import { existsSync } from "node:fs";
import { join } from "node:path";
import { ROOT, PY, OPENAPI, requireVenv } from "./common.mjs";

requireVenv();
const win = process.platform === "win32";
const services = [
  { name: "wallet ", color: 36, cmd: PY, args: ["-m", "uvicorn", "mocks.wallet.app:app", "--port", "4020"] },
  { name: "cnss   ", color: 35, cmd: PY, args: ["-m", "uvicorn", "mocks.cnss.app:app", "--port", "4030"] },
  { name: "backend", color: 32, cmd: PY, args: ["-m", "uvicorn", "app.main:app", "--app-dir", "backend", "--port", "8000"] },
  { name: "web    ", color: 34, cmd: "npm", args: ["run", "dev"], cwd: join(ROOT, "frontend"), shell: win },
];
if (existsSync(OPENAPI)) {
  services.unshift({ name: "prism  ", color: 33, cmd: "npx", args: ["--yes", "@stoplight/prism-cli@5", "mock", OPENAPI, "-p", "4010", "-h", "127.0.0.1"], shell: win });
} else {
  console.warn("\x1b[33m[prism] docs/cih/baas-pro-tpe-openapi.yaml is missing: BaaS calls will use the documented example responses (offline fallback). Copy the file from the hackathon pack.\x1b[0m");
}

const procs = services.map((s) => {
  const p = spawn(s.cmd, s.args, { cwd: s.cwd ?? ROOT, shell: s.shell ?? false, env: process.env });
  const tag = `\x1b[${s.color}m[${s.name}]\x1b[0m `;
  const pipe = (stream) => stream.on("data", (d) => d.toString().split(/\r?\n/).filter(Boolean).forEach((l) => console.log(tag + l)));
  pipe(p.stdout); pipe(p.stderr);
  p.on("exit", (code) => console.log(`${tag}exited with code ${code}`));
  return p;
});
console.log("\nOpen http://localhost:5173  (API docs: http://127.0.0.1:8000/docs)  Ctrl+C to stop.\n");
const stop = () => { procs.forEach((p) => { try { win ? spawn("taskkill", ["/pid", String(p.pid), "/T", "/F"]) : p.kill("SIGTERM"); } catch {} }); setTimeout(() => process.exit(0), 500); };
process.on("SIGINT", stop);
process.on("SIGTERM", stop);
