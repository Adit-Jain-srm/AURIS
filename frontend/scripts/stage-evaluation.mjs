// The Vercel project builds from frontend/. Never copy a working database or secrets.
import { cpSync, existsSync, mkdirSync } from "node:fs";
import { basename, resolve } from "node:path";
import { fileURLToPath, URL } from "node:url";

const root = fileURLToPath(new URL("../", import.meta.url));
const source = resolve(root, "../backend/app");
const target = resolve(root, "_server/app");
const samples = new Set(["analyst.sqlite.gz", "reviewer.sqlite.gz", "documents.zip"]);

if (!existsSync(resolve(source, "web.py"))) {
  throw new Error("Allow files outside the frontend root in Vercel project settings.");
}
mkdirSync(target, { recursive: true });
cpSync(source, target, {
  recursive: true,
  filter(path) {
    const name = basename(path);
    if (["devtools", "__pycache__"].includes(name)) return false;
    return !name.includes(".") || name.endsWith(".py") || samples.has(name);
  },
});
for (const file of samples) {
  if (!existsSync(resolve(target, "scenarios", file))) throw new Error("Missing scenario file " + file);
}
