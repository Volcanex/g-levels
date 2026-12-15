/* Where the browser halves find their node packages (playwright, postcss, stylelint).
   Tried in order: the g-design checkout named by GDESIGN, vendor.py's cache (GLEVELS_NODE,
   default $XDG_CACHE_HOME/glevels/node or ~/.cache/glevels/node), then node's own resolution
   from this file (NODE_PATH, global installs). Install once with
   `npm install --prefix ~/.cache/glevels/node playwright && npx --prefix ~/.cache/glevels/node playwright install chromium`. */
import { createRequire } from "node:module";
import os from "node:os";
import path from "node:path";

export function nodeCache() {
  return process.env.GLEVELS_NODE ||
    path.join(process.env.XDG_CACHE_HOME || path.join(os.homedir(), ".cache"), "glevels", "node");
}

export function nodeRequire() {
  const bases = [];
  if (process.env.GDESIGN) bases.push(path.join(process.env.GDESIGN, "package.json"));
  bases.push(path.join(nodeCache(), "package.json"));
  bases.push(import.meta.url);
  const requires = bases.map(b => createRequire(b));
  const attempt = fn => id => {
    let first;
    for (const r of requires) {
      try { return fn(r, id); } catch (e) {
        if (e.code !== "MODULE_NOT_FOUND") throw e;
        first = first || e;
      }
    }
    first.message = `${id} not found: set GDESIGN, or install it under ${nodeCache()} (npm install --prefix ${nodeCache()} ${id})`;
    throw first;
  };
  const req = attempt((r, id) => r(id));
  req.resolve = attempt((r, id) => r.resolve(id));
  return req;
}
