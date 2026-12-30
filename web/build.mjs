import { execFileSync } from "node:child_process";
import { cpSync, mkdirSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { minify as minifyJs } from "terser";
import CleanCSS from "clean-css";

const out = "../public";
const tmp = ".build";

rmSync(tmp, { recursive: true, force: true });
execFileSync("npx", ["tsc", "-p", ".", "--outDir", tmp, "--removeComments"], { stdio: "inherit" });

rmSync(out, { recursive: true, force: true });
mkdirSync(`${out}/dist`, { recursive: true });

const js = await minifyJs(readFileSync(`${tmp}/app.js`, "utf8"), {
  module: true,
  compress: { passes: 2 },
  mangle: { toplevel: true },
  format: { comments: false },
});
writeFileSync(`${out}/dist/app.js`, js.code);

const config = await minifyJs(readFileSync("config.js", "utf8"), { format: { comments: false } });
writeFileSync(`${out}/config.js`, config.code);

const css = new CleanCSS({ level: 2 }).minify(readFileSync("styles.css", "utf8"));
if (css.errors.length) throw new Error(css.errors.join("\n"));
writeFileSync(`${out}/styles.css`, css.styles);

// index.html has no <pre>, <textarea> or inline scripts, so dropping comments
// and indentation is enough. No HTML minifier dependency is needed.
const html = readFileSync("index.html", "utf8")
  .replace(/<!--[\s\S]*?-->/g, "")
  .replace(/\s*\n\s*/g, "\n")
  .trim();
writeFileSync(`${out}/index.html`, html);

cpSync("favicon.svg", `${out}/favicon.svg`);
cpSync("assets", `${out}/assets`, { recursive: true });
rmSync(tmp, { recursive: true, force: true });
console.log("Built ../public (minified)");
