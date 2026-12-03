// Run the bundle budget (scripts/bundle_budget.py) at the end of `npm run build`: it prints the size of the whole
// current build (every JS, CSS and HTML file index.html reaches) and fails the build when it's over budget.
// Skipped with a note when Basil's Python environment isn't there (a fresh checkout building only the HUD).
import { existsSync } from "node:fs";
import { join } from "node:path";
import { spawnSync } from "node:child_process";

const root = join(import.meta.dirname, "..", "..");
const python = [join(root, ".venv", "Scripts", "python.exe"), join(root, ".venv", "bin", "python")].find(existsSync);
if (!python) {
  console.log("bundle budget: skipped (no .venv)");
} else {
  const run = spawnSync(python, [join(root, "scripts", "bundle_budget.py")], { stdio: "inherit" });
  process.exitCode = run.status ?? 1;
}
