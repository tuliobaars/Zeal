// SPDX-License-Identifier: MIT
// Gen 4's ARD engine (zeal_engine.js, unchanged) on the ADSL
// Zeal built from SDTM, checked against statistics computed here, in plain
// JS, from the ADSL rows: the Python ADSL plugs into Gen 4's JS consumers.
const { test, expect } = require("./fixtures");  // Playwright's, with the scripts' coverage when asked
const path = require("path");
const { build, load, rPage } = require("./harness");

const E = load("zeal_engine.js");
const src = build("adsl.source.json");
const rows = build("adsl.json").rows;
const aeRows = build("adae.json").rows;

const mean = (x) => x.reduce((a, b) => a + b, 0) / x.length;
const sd = (x) => { const m = mean(x); return Math.sqrt(x.reduce((a, b) => a + (b - m) ** 2, 0) / (x.length - 1)); };
const median = (x) => { const s = [...x].sort((a, b) => a - b); const h = s.length >> 1; return s.length % 2 ? s[h] : (s[h - 1] + s[h]) / 2; };
const close = (a, b) => (a === b) || (Number.isNaN(a) && Number.isNaN(b)) || Math.abs(a - b) <= 1e-9 * Math.max(1, Math.abs(a));
const key = (r) => [r.group1_level ?? "Total", r.variable, r.variable_level ?? "", r.stat_name].join("|");

function expected(data, by, num, cat) {
  const out = {};
  const groups = [...new Set(data.map((r) => r[by]))].map((g) => [g, data.filter((r) => r[by] === g)]).concat([["Total", data]]);
  for (const [g, d] of groups) {
    for (const v of num) {
      const x = d.map((r) => r[v]).filter((x) => x !== null);
      Object.assign(out, { [`${g}|${v}||N`]: x.length, [`${g}|${v}||mean`]: mean(x), [`${g}|${v}||sd`]: sd(x),
        [`${g}|${v}||median`]: median(x), [`${g}|${v}||min`]: Math.min(...x), [`${g}|${v}||max`]: Math.max(...x) });
    }
    for (const v of cat) {
      const x = d.map((r) => r[v]).filter((x) => x !== null);
      for (const lv of new Set(data.map((r) => r[v]).filter((x) => x !== null))) {
        const n = x.filter((y) => y === lv).length;
        Object.assign(out, { [`${g}|${v}|${lv}|n`]: n, [`${g}|${v}|${lv}|N`]: x.length, [`${g}|${v}|${lv}|p`]: n / x.length });
      }
    }
  }
  return out;
}

function check(res, exp) {
  const got = {};
  E.flat(res).forEach((r) => { if (r.context === "summary" || r.context === "tabulate") got[key(r)] = r.stat; });
  let compared = 0;
  const wrong = [];
  for (const [k, v] of Object.entries(exp)) {
    if (!(k in got)) { wrong.push(`missing ${k}`); continue; }
    compared++;
    if (!close(got[k], v)) wrong.push(`${k}: engine ${got[k]} expected ${v}`);
  }
  return { compared, wrong };
}

test("DMT01_ARD (demographics) on Zeal's ADSL: every statistic", () => {
  const res = E.ard("DMT01_ARD", src, {});
  const saf = rows.filter((r) => r.SAFFL === "Y");
  const exp = expected(saf, "ACTARM", ["AGE", "BMRKR1"], ["AGEGR1", "SEX", "ETHNIC", "RACE", "COUNTRY", "BMRKR2"]);
  const { compared, wrong } = check(res, exp);
  expect(wrong).toEqual([]);
  expect(compared).toBeGreaterThan(300);
  expect(res.arms).toEqual(["A: Drug X", "B: Placebo", "C: Combination"]);
  // BMRKR2 has one missing value (golden subject 0010): N counts the others
  const n = E.flat(res).find((r) => !r.group1 && r.variable === "BMRKR2" && r.stat_name === "N");
  expect(n.stat).toBe(saf.filter((r) => r.BMRKR2 !== null).length);
});

test("DST01_ARD (disposition) on Zeal's ADSL", () => {
  const res = E.ard("DST01_ARD", src, {});
  const exp = expected(rows, "ARM", [], ["EOSSTT", "EOTSTT"]);
  const { compared, wrong } = check(res, exp);
  expect(wrong).toEqual([]);
  expect(compared).toBeGreaterThan(40);
  // reasons among the discontinued, out of every subject of the arm
  const disc = rows.filter((r) => r.EOSSTT === "DISCONTINUED");
  const got = E.flat(res).filter((r) => r.variable === "DCSREAS" && r.stat_name === "n" && !r.group1);
  for (const r of got) expect(r.stat).toBe(disc.filter((d) => d.DCSREAS === r.variable_level).length);
  expect(got.find((r) => r.variable_level === "DEATH").stat).toBe(rows.filter((r) => r.DTHFL === "Y").length);
});

test("the engine's filters work on Zeal's columns", () => {
  const res = E.ard("DMT01_ARD", src, { sex: ["F"], age: [40, 60] });
  const sub = rows.filter((r) => r.SAFFL === "Y" && r.SEX === "F" && r.AGE >= 40 && r.AGE <= 60);
  const { wrong } = check(res, expected(sub, "ACTARM", ["AGE"], ["RACE"]));
  expect(wrong).toEqual([]);
  const region = E.ard("DMT01_ARD", src, { region: ["Asia"] });
  const total = E.flat(region).find((r) => !r.group1 && r.variable === "AGE" && r.stat_name === "N");
  expect(total.stat).toBe(rows.filter((r) => r.SAFFL === "Y" && r.REGION1 === "Asia").length);
});

test("the display table is made from Zeal's ARD", () => {
  const res = E.ard("DMT01_ARD", src, {});
  const t = E.display(res);
  const saf = rows.filter((r) => r.SAFFL === "Y");
  const perArm = ["A: Drug X", "B: Placebo", "C: Combination"].map((a) => saf.filter((r) => r.ACTARM === a).length);
  expect(t.columns.map((c) => c.label)).toEqual(["A: Drug X", "B: Placebo", "C: Combination", "All Patients"]);
  expect(t.columns.map((c) => c.n)).toEqual([...perArm, saf.length]);
  const heads = t.rows.filter((r) => r.kind === "head").map((r) => r.label);
  expect(heads).toEqual(["Age (yr)", "Age group", "Sex", "Ethnicity", "Race", "Country", "Continuous biomarker 1", "Categorical biomarker 2"]);
  // the BMRKR2 levels in the spec's codelist order, not alphabetical
  const i = t.rows.findIndex((r) => r.label === "Categorical biomarker 2");
  expect(t.rows.slice(i + 1, i + 4).map((r) => r.label)).toEqual(["LOW", "MEDIUM", "HIGH"]);
  expect(E.csv(res).split("\n").length).toBeGreaterThan(300);
});

test("AET01_ARD (safety summary) on Zeal's ADSL and ADAE", () => {
  const res = E.ard("AET01_ARD", src, {});
  const f = E.flat(res);
  const saf = rows.filter((r) => r.SAFFL === "Y");
  const ae = aeRows.filter((r) => r.SAFFL === "Y" && r.ANL01FL === "Y");
  const arms = ["A: Drug X", "B: Placebo", "C: Combination", "Total"];
  const patients = (arm, pred) => new Set(ae.filter((r) => (arm === "Total" || r.ACTARM === arm) && pred(r)).map((r) => r.USUBJID)).size;
  const MOD = ["DRUG INTERRUPTED", "DOSE INCREASED", "DOSE REDUCED"];
  const flags = {
    ANY: () => true, FATAL: (r) => r.AESDTH === "Y", SER: (r) => r.AESER === "Y", WD: (r) => r.AEACN === "DRUG WITHDRAWN",
    DSM: (r) => MOD.includes(r.AEACN), REL: (r) => r.AEREL === "Y", SEV: (r) => r.AESEV === "SEVERE",
    SERWD: (r) => r.AESER === "Y" && r.AEACN === "DRUG WITHDRAWN", RELSER: (r) => r.AESER === "Y" && r.AEREL === "Y",
  };
  const wrong = [];
  for (const arm of arms) {
    const N = arm === "Total" ? saf.length : saf.filter((r) => r.ACTARM === arm).length;
    for (const [v, pred] of Object.entries(flags)) {
      const get = (stat) => f.find((r) => r.variable === v && r.stat_name === stat && (arm === "Total" ? !r.group1 : r.group1_level === arm));
      if (get("n").stat !== patients(arm, pred)) wrong.push(`${arm} ${v} n ${get("n").stat} vs ${patients(arm, pred)}`);
      if (get("N").stat !== N) wrong.push(`${arm} ${v} N`);
    }
    const nAE = f.find((r) => r.variable === "N_AE" && (arm === "Total" ? !r.group1 : r.group1_level === arm)).stat;
    if (nAE !== ae.filter((r) => arm === "Total" || r.ACTARM === arm).length) wrong.push(`${arm} N_AE`);
  }
  expect(wrong).toEqual([]);
  // the engine's "patients with any AE" is the ADaM first-occurrence flag
  const any = f.find((r) => r.variable === "ANY" && !r.group1 && r.stat_name === "n").stat;
  expect(any).toBe(aeRows.filter((r) => r.AOCCFL === "Y" && r.SAFFL === "Y").length);
});

test("AET02_ARD (by body system and term): the engine counts what AOCCSFL / AOCCPFL flag", () => {
  const f = E.flat(E.ard("AET02_ARD", src, {}));
  const te = aeRows.filter((r) => r.SAFFL === "Y" && r.ANL01FL === "Y");
  const wrong = [];
  let compared = 0;
  // groups by name: the arm (ACTARM, absent in the Total column) and the body system (AEBODSYS)
  const group = (r, name) => { for (let k = 1; k <= 4; k++) if (r["group" + k] === name) return r["group" + k + "_level"]; return undefined; };
  for (const r of f.filter((x) => x.context === "hierarchical" && x.stat_name === "n")) {
    const arm = group(r, "ACTARM");
    const inArm = (x) => arm === undefined || x.ACTARM === arm;
    let flagged;
    if (r.variable === "AEBODSYS") flagged = te.filter((x) => inArm(x) && x.AEBODSYS === r.variable_level && x.AOCCSFL === "Y").length;
    else if (r.variable === "AEDECOD") flagged = te.filter((x) => inArm(x) && x.AEBODSYS === group(r, "AEBODSYS") && x.AEDECOD === r.variable_level && x.AOCCPFL === "Y").length;
    else if (r.variable === "..ard_hierarchical_overall..") flagged = te.filter((x) => inArm(x) && x.AOCCFL === "Y").length;
    else continue;
    compared++;
    if (flagged !== r.stat) wrong.push(`${arm || "Total"} ${r.variable}=${r.variable_level}: engine ${r.stat}, flags ${flagged}`);
  }
  expect(wrong).toEqual([]);
  expect(compared).toBeGreaterThan(60);
  // the display: one row per body system and term, sorted as the engine sorts
  const t = E.display(E.ard("AET02_ARD", src, {}));
  expect(t.columns.map((c) => c.n)).toEqual([133, 133, 133, 399]);
});

test("baseline: the engine still equals R's ARDs on Gen 4's own data", () => {
  // learn.ards in Gen 4's index.html: ARDs R computed when the page was
  // built. Where the keys meet (the tern-derived ARDs nest some rows under
  // another group: DCSREAS under EOSSTT, AET01's ANY), 0 differences.
  const page = rPage();
  const bundled = page.sources.find((s) => s.key === "data");
  const k = (r) => {
    const g = [];
    for (let i = 1; i <= 4; i++) if (r["group" + i] != null) g.push(r["group" + i] + "=" + r["group" + i + "_level"]);
    return g.sort().join("|") + "#" + r.variable + "#" + (r.variable_level ?? "") + "#" + r.stat_name;
  };
  const pairs = { DMT01_ARD: "DMT01", AET01_ARD: "AET01", AET02_ARD: "AET02", DST01_ARD: "DST01" };
  const summary = {};
  for (const [out, legacy] of Object.entries(pairs)) {
    const L = page.learn.ards[legacy].rows;
    const n = L.data[L.cols[0]].length;
    const R = {};
    for (let i = 0; i < n; i++) {
      const r = {};
      L.cols.forEach((c) => { r[c] = L.data[c][i]; });
      if (r.context !== "attributes") R[k(r)] = r.stat;
    }
    const J = {};
    E.flat(E.ard(out, bundled, {})).forEach((r) => { if (r.context !== "attributes") J[k(r)] = r.stat; });
    let common = 0, different = 0;
    for (const key of Object.keys(R)) if (key in J) { common++; if (!(R[key] === J[key] || close(R[key], J[key]) || (R[key] === null && Number.isNaN(J[key])))) different++; }
    summary[out] = { common, different };
  }
  expect(summary).toEqual({
    DMT01_ARD: { common: 370, different: 0 }, AET01_ARD: { common: 142, different: 0 },
    AET02_ARD: { common: 257, different: 0 }, DST01_ARD: { common: 82, different: 0 },
  });
});
