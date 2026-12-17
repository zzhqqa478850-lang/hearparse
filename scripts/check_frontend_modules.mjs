#!/usr/bin/env node
/**
 * Static ES Modules validator for HearParse frontend (`frontend/js/*.js`).
 *
 * Verifies with zero external dependencies:
 * 1. Native V8 ES Module syntax check (`node --input-type=module --check`).
 * 2. Relative import path existence (all imports stay within `frontend/js/`).
 * 3. Named/default import-export integrity across modules.
 * 4. Strict acyclic dependency graph (DAG) with cycle diagnostics.
 * 5. `frontend/index.html` asset link consistency (`/css/*.css`, `/js/main.js`).
 */

import fs from "node:fs";
import path from "node:path";
import { spawnSync } from "node:child_process";
import { fileURLToPath } from "node:url";

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);
const REPO_ROOT = path.resolve(__dirname, "..");
const FRONTEND_DIR = path.join(REPO_ROOT, "frontend");
const JS_DIR = path.join(FRONTEND_DIR, "js");
const INDEX_HTML = path.join(FRONTEND_DIR, "index.html");

const errors = [];

/**
 * Strips JS comments while preserving strings/template literals so regex parsing
 * of top-level import/export statements never matches commented-out code.
 */
function stripComments(src) {
  let out = "";
  let i = 0;
  const n = src.length;
  let state = "code"; // code | sq | dq | tpl | line | block
  while (i < n) {
    const ch = src[i];
    const next = i + 1 < n ? src[i + 1] : "";
    if (state === "line") {
      if (ch === "\n") {
        state = "code";
        out += "\n";
      }
      i += 1;
      continue;
    }
    if (state === "block") {
      if (ch === "*" && next === "/") {
        state = "code";
        out += "  ";
        i += 2;
      } else {
        out += ch === "\n" ? "\n" : " ";
        i += 1;
      }
      continue;
    }
    if (state === "sq" || state === "dq" || state === "tpl") {
      out += ch;
      if (ch === "\\" && i + 1 < n) {
        out += next;
        i += 2;
        continue;
      }
      if ((state === "sq" && ch === "'") || (state === "dq" && ch === '"') || (state === "tpl" && ch === "`")) {
        state = "code";
      }
      i += 1;
      continue;
    }
    // code state
    if (ch === "/" && next === "/") {
      state = "line";
      i += 2;
      continue;
    }
    if (ch === "/" && next === "*") {
      state = "block";
      i += 2;
      continue;
    }
    if (ch === "'") state = "sq";
    else if (ch === '"') state = "dq";
    else if (ch === "`") state = "tpl";
    out += ch;
    i += 1;
  }
  return out;
}

function checkSyntax(relName, src) {
  const res = spawnSync(process.execPath, ["--input-type=module", "--check"], {
    input: src,
    encoding: "utf-8",
  });
  if (res.status !== 0) {
    const detail = (res.stderr || res.stdout || "").trim();
    errors.push(`[syntax] ${relName}: ES Module syntax error:\n${detail}`);
  }
}

function parseExports(cleanSrc) {
  const exportsSet = new Set();
  const reExports = [];

  // export [async] function name / export class name
  for (const m of cleanSrc.matchAll(/\bexport\s+(?:async\s+)?(?:function\*?|class)\s+([A-Za-z_$][A-Za-z0-9_$]*)/g)) {
    exportsSet.add(m[1]);
  }

  // export const|let|var name (supports simple destructuring or direct declarations)
  for (const m of cleanSrc.matchAll(/\bexport\s+(?:const|let|var)\s+([A-Za-z_$][A-Za-z0-9_$]*)/g)) {
    exportsSet.add(m[1]);
  }
  for (const m of cleanSrc.matchAll(/\bexport\s+(?:const|let|var)\s*\{([^}]+)\}\s*=/g)) {
    for (const part of m[1].split(",")) {
      const trimmed = part.trim();
      if (!trimmed) continue;
      const rhs = trimmed.includes(":") ? trimmed.split(":")[1].trim() : trimmed;
      const ident = rhs.split("=")[0].trim();
      if (/^[A-Za-z_$][A-Za-z0-9_$]*$/.test(ident)) exportsSet.add(ident);
    }
  }

  // export default ...
  if (/\bexport\s+default\b/.test(cleanSrc)) {
    exportsSet.add("default");
  }

  // export { a, b as c } [from "./mod.js"]
  for (const m of cleanSrc.matchAll(/\bexport\s*\{([\s\S]*?)\}(?:\s*from\s*["']([^"']+)["'])?/g)) {
    const body = m[1];
    const fromSpec = m[2] || null;
    for (const rawItem of body.split(",")) {
      const item = rawItem.trim();
      if (!item) continue;
      const asMatch = item.match(/^([A-Za-z_$][A-Za-z0-9_$]*)\s+as\s+([A-Za-z_$][A-Za-z0-9_$]*)$/);
      if (asMatch) {
        exportsSet.add(asMatch[2]);
        if (fromSpec) reExports.push({ from: fromSpec, imported: asMatch[1], exported: asMatch[2] });
      } else if (/^[A-Za-z_$][A-Za-z0-9_$]*$/.test(item)) {
        exportsSet.add(item);
        if (fromSpec) reExports.push({ from: fromSpec, imported: item, exported: item });
      }
    }
  }

  // export * from "./mod.js"
  for (const m of cleanSrc.matchAll(/\bexport\s*\*\s*(?:as\s+([A-Za-z_$][A-Za-z0-9_$]*)\s+)?from\s*["']([^"']+)["']/g)) {
    if (m[1]) {
      exportsSet.add(m[1]);
    } else {
      reExports.push({ from: m[2], star: true });
    }
  }

  return { exportsSet, reExports };
}

function parseImports(cleanSrc) {
  const imports = [];
  // Match static import statements (multiline safe)
  const importRe = /^\s*import\s+([\s\S]*?)\s+from\s*["']([^"']+)["']\s*;?/gm;
  for (const m of cleanSrc.matchAll(importRe)) {
    const clause = m[1].trim();
    const spec = m[2].trim();
    const names = [];
    let hasDefault = false;
    let isNamespace = false;

    const braceMatch = clause.match(/\{([\s\S]*?)\}/);
    if (braceMatch) {
      for (const rawItem of braceMatch[1].split(",")) {
        const item = rawItem.trim();
        if (!item) continue;
        const asMatch = item.match(/^([A-Za-z_$][A-Za-z0-9_$]*)\s+as\s+[A-Za-z_$][A-Za-z0-9_$]*$/);
        if (asMatch) names.push(asMatch[1]);
        else if (/^[A-Za-z_$][A-Za-z0-9_$]*$/.test(item)) names.push(item);
      }
    }
    const beforeBrace = clause.split("{")[0].replace(/,\s*$/, "").trim();
    if (beforeBrace) {
      if (beforeBrace.startsWith("*")) isNamespace = true;
      else if (/^[A-Za-z_$][A-Za-z0-9_$]*$/.test(beforeBrace)) hasDefault = true;
    }

    imports.push({ spec, names, hasDefault, isNamespace });
  }

  // Side-effect-only imports: import "./foo.js";
  const bareRe = /^\s*import\s*["']([^"']+)["']\s*;?/gm;
  for (const m of cleanSrc.matchAll(bareRe)) {
    imports.push({ spec: m[1].trim(), names: [], hasDefault: false, isNamespace: false });
  }
  return imports;
}

function collectJsFiles(dir) {
  const out = [];
  for (const entry of fs.readdirSync(dir, { withFileTypes: true })) {
    const full = path.join(dir, entry.name);
    if (entry.isDirectory()) {
      out.push(...collectJsFiles(full));
    } else if (entry.isFile() && /\.(?:mjs|js)$/i.test(entry.name)) {
      out.push(full);
    }
  }
  return out.sort();
}

function main() {
  if (!fs.existsSync(JS_DIR)) {
    console.error(`ERROR: Missing frontend/js directory at ${JS_DIR}`);
    process.exit(1);
  }

  const files = collectJsFiles(JS_DIR);
  if (files.length === 0) {
    console.error("ERROR: No JS modules found under frontend/js/");
    process.exit(1);
  }

  const modules = new Map();
  for (const fullPath of files) {
    const rel = path.relative(JS_DIR, fullPath).replaceAll("\\", "/");
    const src = fs.readFileSync(fullPath, "utf-8");
    checkSyntax(`frontend/js/${rel}`, src);
    const clean = stripComments(src);
    const { exportsSet, reExports } = parseExports(clean);
    const imports = parseImports(clean);
    modules.set(rel, { fullPath, rel, exportsSet, reExports, imports, deps: [] });
  }

  // Resolve star re-exports transitively (bounded iterations)
  for (let pass = 0; pass < modules.size; pass += 1) {
    let changed = false;
    for (const mod of modules.values()) {
      for (const reExp of mod.reExports) {
        if (!reExp.star || !reExp.from.startsWith(".")) continue;
        const targetAbs = path.resolve(path.dirname(mod.fullPath), reExp.from);
        const targetRel = path.relative(JS_DIR, targetAbs).replaceAll("\\", "/");
        const target = modules.get(targetRel);
        if (!target) continue;
        for (const sym of target.exportsSet) {
          if (sym !== "default" && !mod.exportsSet.has(sym)) {
            mod.exportsSet.add(sym);
            changed = true;
          }
        }
      }
    }
    if (!changed) break;
  }

  // Validate import targets and exported symbols
  for (const mod of modules.values()) {
    const allEdges = [
      ...mod.imports,
      ...mod.reExports.map((r) => ({
        spec: r.from,
        names: r.imported ? [r.imported] : [],
        hasDefault: false,
        isNamespace: Boolean(r.star),
      })),
    ];

    for (const imp of allEdges) {
      if (!imp.spec.startsWith(".")) {
        errors.push(`[import] frontend/js/${mod.rel}: non-relative specifier "${imp.spec}" is disallowed (must stay zero-bundler native ESM)`);
        continue;
      }
      const targetAbs = path.resolve(path.dirname(mod.fullPath), imp.spec);
      const targetRel = path.relative(JS_DIR, targetAbs).replaceAll("\\", "/");
      if (targetRel.startsWith("..") || path.isAbsolute(targetRel)) {
        errors.push(`[import] frontend/js/${mod.rel}: import "${imp.spec}" escapes frontend/js/`);
        continue;
      }
      const target = modules.get(targetRel);
      if (!target) {
        errors.push(`[import] frontend/js/${mod.rel}: target module not found "${imp.spec}"`);
        continue;
      }
      mod.deps.push(targetRel);
      if (imp.hasDefault && !target.exportsSet.has("default")) {
        errors.push(`[export] frontend/js/${mod.rel}: imports default from "${imp.spec}", which has no default export`);
      }
      for (const sym of imp.names) {
        if (!target.exportsSet.has(sym)) {
          errors.push(`[export] frontend/js/${mod.rel}: imports missing symbol "${sym}" from "${imp.spec}"`);
        }
      }
    }
  }

  // Detect dependency cycles (strict DAG check)
  const color = new Map(); // 0=unvisited, 1=visiting, 2=done
  const stack = [];
  function dfs(node) {
    color.set(node, 1);
    stack.push(node);
    const mod = modules.get(node);
    for (const dep of mod.deps) {
      const c = color.get(dep) || 0;
      if (c === 1) {
        const idx = stack.indexOf(dep);
        const cycle = [...stack.slice(idx), dep].join(" -> ");
        errors.push(`[cycle] Circular ES Module dependency detected: ${cycle}`);
      } else if (c === 0) {
        dfs(dep);
      }
    }
    stack.pop();
    color.set(node, 2);
  }
  for (const rel of modules.keys()) {
    if ((color.get(rel) || 0) === 0) dfs(rel);
  }

  // Validate frontend/index.html asset references
  if (!fs.existsSync(INDEX_HTML)) {
    errors.push("[html] Missing frontend/index.html");
  } else {
    const html = fs.readFileSync(INDEX_HTML, "utf-8");
    if (!/<script\s+type=["']module["']\s+src=["']\/js\/main\.js["']\s*><\/script>/i.test(html)) {
      errors.push('[html] frontend/index.html must load `<script type="module" src="/js/main.js"></script>`');
    }
    for (const m of html.matchAll(/(?:href|src)=["'](\/(?:css|js)\/[^"'?#]+)["']/gi)) {
      const assetRel = m[1].replace(/^\//, "");
      const assetFull = path.join(FRONTEND_DIR, assetRel);
      if (!fs.existsSync(assetFull)) {
        errors.push(`[html] frontend/index.html references missing asset "/${assetRel}"`);
      }
    }
  }

  if (errors.length > 0) {
    console.error(`FAILED: ${errors.length} frontend ES Module check error(s):`);
    for (const err of errors) console.error(`  - ${err}`);
    process.exit(1);
  }

  console.log(
    `OK: ${modules.size} frontend ES Modules verified (syntax clean, exports matched, strict acyclic DAG, index.html assets valid)`
  );
}

main();
