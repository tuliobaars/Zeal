// SPDX-License-Identifier: MIT
// Run an R script with webR (R compiled to WebAssembly) under Node, for machines without R.
// Usage: node webr_run.mjs <webr dist dir> <script.R> <log file> [NAME=/abs/path ...]
// The host file system is mounted at /host; NAME=path pairs become environment variables
// pointing inside it. Exit code 0 when the script ran without error.
import { pathToFileURL } from "node:url";
import path from "node:path";

const [dist, script, logFile, ...envPairs] = process.argv.slice(2);
const { WebR } = await import(pathToFileURL(path.join(dist, "webr.mjs")).href);
const webR = new WebR({ baseUrl: dist + "/", interactive: false });
await webR.init();
await webR.FS.mkdir("/host");
await webR.FS.mount("NODEFS", { root: "/" }, "/host");
const q = (s) => JSON.stringify(s);
const setenv = envPairs.map((p) => { const i = p.indexOf("="); return `${p.slice(0, i)} = ${q("/host" + p.slice(i + 1))}`; });
const code = `
zl_log <- file(${q("/host" + logFile)}, open = "wt")
sink(zl_log); sink(zl_log, type = "message")
${setenv.length ? `Sys.setenv(${setenv.join(", ")})` : ""}
zl_ok <- tryCatch({ source(${q("/host" + script)}, local = new.env()); TRUE },
  error = function(e) { cat("ERROR:", conditionMessage(e), "\\nIN:", paste(deparse(conditionCall(e)), collapse = " "), "\\n"); FALSE })
sink(type = "message"); sink(); close(zl_log)
zl_ok
`;
const ok = await webR.evalRBoolean(code);
webR.close();
process.exit(ok ? 0 : 1);
