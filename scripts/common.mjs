// Shared helpers for the npm scripts. Plain Node, so they work the same on Windows, macOS and Linux.
import { existsSync } from "node:fs";
import { join, dirname } from "node:path";
import { fileURLToPath } from "node:url";

export const ROOT = join(dirname(fileURLToPath(import.meta.url)), "..");
export const PY = process.platform === "win32"
  ? join(ROOT, ".venv", "Scripts", "python.exe")
  : join(ROOT, ".venv", "bin", "python");
export const OPENAPI = join(ROOT, "docs", "cih", "baas-pro-tpe-openapi.yaml");

export function requireVenv() {
  if (!existsSync(PY)) {
    console.error("Python virtualenv not found. Run:  npm run setup");
    process.exit(1);
  }
}
