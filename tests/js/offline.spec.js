// SPDX-License-Identifier: MIT
// Gen 4's offline stand-in (zeal_standin.js, unchanged):
// its JS code writer against the R code of all 139 templates, and what it
// writes for Zeal's ADSL graph.
const { test, expect } = require("./fixtures");  // Playwright's, with the scripts' coverage when asked
const fs = require("fs");
const path = require("path");
const zlib = require("zlib");
const { WWW, build, load, rPage } = require("./harness");

const O = load("zeal_standin.js");
const page = rPage();
const norm = (code) => String(code).split("\n").filter((l) => !/^\s*#/.test(l)).join("\n").replace(/#[^"\n]*$/gm, "").replace(/\s+/g, "");

test("the JS code writer gives R's code for all 139 templates", () => {
  // compared with the canvas's own code (status.code): for the four {cards}
  // templates that is R v2.0, not the deck's R v1 card (the tern translation)
  const ids = Object.keys(page.canvas.templates);
  const different = ids.filter((id) => {
    const t = page.canvas.templates[id];
    return norm(O.compile(t.graph, t.graph.packages)) !== norm(t.status.code);
  });
  expect(ids.length).toBe(139);
  expect(different).toEqual([]);
});

test("comparing with the deck's R v1 card instead flags exactly the four {cards} templates", () => {
  const ids = Object.keys(page.canvas.templates).filter((id) => {
    const t = page.canvas.templates[id];
    const r1 = t.deck.find((c) => c.id === "r1");
    return norm(O.compile(t.graph, t.graph.packages)) !== norm(r1.code);
  });
  expect(ids.sort()).toEqual(["AET01_ARD", "AET02_ARD", "DMT01_ARD", "DST01_ARD"]);
});

test("fix 5: Gen 4's scripts load with a plain require() under an ES-module loader", () => {
  // Playwright's loader gives a module no `this`: before the fix this threw
  const P = require(path.join(WWW, "zeal_standin.js"));
  const E = require(path.join(WWW, "zeal_engine.js"));
  const HL = require(path.join(WWW, "zeal_highlight.js"));
  expect(typeof P.compile).toBe("function");
  expect(typeof E.ard).toBe("function");
  expect(typeof HL).toBe("object");
});

test("fix 4: the JS writer writes Zeal graphs in Python, exactly as the Python runtime does", () => {
  const registry = {};
  build("registry.json").blocks.forEach((b) => { registry[b.fn] = b; });
  const cases = build("codegen.cases.json");
  expect(cases.length).toBeGreaterThanOrEqual(13);
  const different = [];
  for (const c of cases) {
    const js = O.compile(c.graph, c.graph.packages, { registry });
    if (js !== c.code) different.push({ name: c.name, js: js.split("\n").find((l, i) => l !== c.code.split("\n")[i]) });
  }
  expect(different).toEqual([]);
});

test("fix 4: with the registry, Gen 4's templates are still R, identical to R's", () => {
  const registry = {};
  build("registry.json").blocks.forEach((b) => { registry[b.fn] = b; });
  const ids = Object.keys(page.canvas.templates).filter((id) => {
    const t = page.canvas.templates[id];
    return norm(O.compile(t.graph, t.graph.packages, { registry })) !== norm(t.status.code);
  });
  expect(ids).toEqual([]);
});

test("the JS reader of R literals agrees with Python's on every template argument", () => {
  // zeal.rlit reads 2,053 of the 2,809 template arguments as literals: the JS reader the same ones
  let literal = 0, total = 0;
  for (const t of Object.values(page.canvas.templates)) {
    for (const n of t.graph.nodes) for (const a of n.args || []) {
      if (a.value === undefined) continue;
      total++;
      try { O.readR(a.value); literal++; } catch (e) { /* R code */ }
    }
  }
  expect([literal, total]).toEqual([2053, 2809]);
});
