# SPDX-License-Identifier: MIT
"""Static checks of generated SAS programs (no SAS needed).

Catches the structural mistakes that break a SAS program before it runs:
unbalanced macro definitions, calls to undefined macros or FCMP functions,
undefined macro variables, unterminated strings, unbalanced parentheses, DO /
SELECT blocks without END, and text variables assigned in a DATA step before a
LENGTH statement (SAS would size them from the first value and truncate later ones).
"""
from __future__ import annotations

import re

MACRO_KEYWORDS = {
    "macro", "mend", "let", "local", "global", "if", "then", "else", "do", "to", "by", "end", "put", "abort",
    "str", "nrstr", "quote", "bquote", "nrbquote", "superq", "unquote", "scan", "qscan", "substr", "qsubstr",
    "upcase", "qupcase", "lowcase", "length", "index", "eval", "sysevalf", "sysfunc", "qsysfunc", "sysget",
    "include", "return", "goto", "while", "until", "symdel", "syscall", "cmpres", "trim", "left",
}
AUTOMATIC_VARS = {"sqlobs", "syserr", "sysdate", "sysdate9", "sysver", "sysscp", "syslast"}


def _strip(code: str) -> tuple[str, list[str]]:
    """Remove comments and blank out string literals; report unterminated strings."""
    out: list[str] = []
    problems: list[str] = []
    i, n = 0, len(code)
    while i < n:
        if code.startswith("/*", i):
            j = code.find("*/", i + 2)
            if j < 0:
                problems.append("unterminated /* comment")
                break
            i = j + 2
            out.append(" ")
            continue
        c = code[i]
        if c in "'\"":
            j = i + 1
            while True:
                j = code.find(c, j)
                if j < 0:
                    line = code.count("\n", 0, i) + 1
                    problems.append(f"unterminated string starting on line {line}")
                    j = n
                    break
                if j + 1 < n and code[j + 1] == c:
                    j += 2
                    continue
                break
            lit = code[i:j + 1]
            # keep macro references of double-quoted strings (they resolve), blank the rest
            inner = re.findall(r"&\w+", lit) if c == '"' else []
            out.append(c + " ".join(inner) + c)
            i = j + 1
            continue
        out.append(c)
        i += 1
    return "".join(out), problems


def lint_sas(code: str) -> list[str]:
    """Problems found in a SAS program (empty when none)."""
    text, problems = _strip(code)

    # macro definitions
    defs = re.findall(r"%macro\s+(\w+)", text, re.I)
    mends = re.findall(r"%mend\b", text, re.I)
    if len(defs) != len(mends):
        problems.append(f"{len(defs)} %macro definitions but {len(mends)} %mend")
    defined = {d.lower() for d in defs}
    for m in set(re.findall(r"%(\w+)(?![\w&])", text)):
        ml = m.lower()
        if ml not in MACRO_KEYWORDS and ml not in defined:
            problems.append(f"call of undefined macro %{m}")

    # macro variables
    known = set(AUTOMATIC_VARS)
    for pat in (r"%let\s+(\w+)", r"%local\s+([\w ]+?);", r"%global\s+([\w ]+?);", r"%do\s+(\w+)\s*=", r"into\s*:\s*(\w+)",
                r"into\s*:\s*&(\w+)", r"symputx?\(\s*'(\w+)'"):
        for g in re.findall(pat, text, re.I):
            known |= {x.lower() for x in g.split()}
    for params in re.findall(r"%macro\s+\w+\s*\(([^)]*)\)", text, re.I):
        known |= {x.split("=")[0].strip().lower() for x in params.split(",") if x.strip()}
    for v in set(re.findall(r"&&?(\w+)", text)):
        base = v.lower().split(".")[0]
        if base not in known and not any(base.startswith(k) for k in ("zl_coded_", "zl_adam_vars_", "zl_adam_keys_")):
            problems.append(f"macro variable &{v} is never defined")

    # FCMP functions
    fcmp = {f.lower() for f in re.findall(r"\bfunction\s+(\w+)\s*\(", text, re.I)}
    for f in set(re.findall(r"(?<![%\w.&])(zl_\w+)\s*\(", text)):
        if f.lower() not in fcmp and f.lower() not in defined:
            problems.append(f"call of undefined function {f}()")

    # statements: parentheses
    for k, stmt in enumerate(re.split(r";", text)):
        if stmt.count("(") != stmt.count(")"):
            line = text[: text.find(stmt)].count("\n") + 1 if stmt.strip() else 0
            problems.append(f"unbalanced parentheses near line {line}: {' '.join(stmt.split())[:90]}")

    # DO / SELECT ... END outside PROC SQL
    no_sql = re.sub(r"\bproc\s+sql\b.*?\bquit\s*;", " ", text, flags=re.I | re.S)
    opens = len(re.findall(r"(?<![%\w])do(?:\s*;|\s+over\b|\s+while\b|\s+until\b|\s+\w+\s*=)", no_sql, re.I))
    opens += len(re.findall(r"(?<![%\w])select\s*(?:\(|;)", no_sql, re.I))
    ends = len(re.findall(r"(?<![%\w])end\s*;", no_sql, re.I))
    if opens != ends:
        problems.append(f"{opens} DO / SELECT blocks but {ends} END statements")
    if len(re.findall(r"%do\b", text, re.I)) != len(re.findall(r"%end\b", text, re.I)):
        problems.append("%DO and %END are not balanced")

    # text variables assigned before any LENGTH in a DATA step
    for step in re.findall(r"\bdata\s+[\w&.()=' ]+;(.*?)\brun\s*;", no_sql, re.I | re.S):
        declared = {v.lower() for v in re.findall(r"\b(\w+)\b(?=[^;]*\$\s*\d+)", " ".join(re.findall(r"\blength\b([^;]*);", step, re.I)))}
        declared |= {v.lower() for v in re.findall(r"\barray\s+(\w+)", step, re.I)}
        for var in re.findall(r"(?<![\w.])(_z\w+)\s*=\s*''\s*;", step):
            if var.lower() not in declared:
                problems.append(f"text variable {var} is first set to '' without a LENGTH (it would be 1 character)")
    return sorted(set(problems))
