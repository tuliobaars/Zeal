/* SPDX-License-Identifier: MIT
 * Zeal Protocol & Deliverable Tracker UI controller (v1).
 * Works 100% offline in both live local SQLite API mode (/api/*) and
 * self-contained static HTML bundle mode (window.__TRACKER_DATA__).
 */
(function (global) {
  "use strict";

  var doc = document;

  var STATUS_COLOR = {
    "Not started": "grey",
    "In progress": "teal",
    "Ready for QC": "violet",
    "In QC": "violet",
    "QC issues": "crimson",
    "Done": "mint",
    "Blocked": "crimson"
  };

  var PRIORITY_COLOR = { High: "crimson", Medium: "violet", Low: "mint" };
  var RISK_COLOR = { High: "crimson", Medium: "violet", Low: "mint" };

  var S = {
    mode: "live",
    view: "tracker",
    studyId: "",
    snapshot: null,
    selectedDeliverableId: null,
    filters: { query: "", status: "", type: "", priority: "" },
    sort: { key: "position", dir: 1 },
    catalogCtrl: null,
    dashboardCtrl: null,
    auth: { multi: false, sso: false, sessions: {}, current: "", users: [] },
    proto: { type: "protocol", from: "", to: "", pinned: false, diff: null, diffKey: "" },
    qc: {},
    qcSeq: 0,    // request sequencing: only the newest response may update state
    snapSeq: 0
  };

  var QC_CONTROLLED = { "Ready for QC": 1, "In QC": 1, "QC issues": 1, "Done": 1 };
  var LEVEL_COLOR = { major: "crimson", minor: "violet", schedule: "teal", removed: "crimson", info: "grey" };
  var FLAG_COLOR = { stale: "crimson", reqc: "violet", schedule: "teal", removed: "grey" };

  function $(sel, ctx) { return (ctx || doc).querySelector(sel); }
  function $$(sel, ctx) { return Array.prototype.slice.call((ctx || doc).querySelectorAll(sel)); }

  function esc(val) {
    return String(val === null || val === undefined ? "" : val).replace(/[&<>"']/g, function (ch) {
      return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[ch];
    });
  }

  function toast(msg) {
    var el = doc.createElement("div");
    el.className = "za-toast";
    el.setAttribute("role", "status");
    el.textContent = msg;
    doc.body.appendChild(el);
    setTimeout(function () { if (el.parentNode) el.parentNode.removeChild(el); }, 2800);
  }

  /* ---- Local actor sessions (multi-user mode) ----
   * Bearer tokens live in sessionStorage (cleared when the tab closes). Several actors can be
   * signed in on one workstation; the actor switcher picks which token is sent. */
  function loadSessions() {
    try {
      var raw = JSON.parse(sessionStorage.getItem("zeal:sessions") || "{}");
      S.auth.sessions = raw.sessions || {};
      S.auth.current = raw.current || "";
    } catch (e) { S.auth.sessions = {}; S.auth.current = ""; }
  }

  function saveSessions() {
    try {
      sessionStorage.setItem("zeal:sessions", JSON.stringify({ sessions: S.auth.sessions, current: S.auth.current }));
    } catch (e) { /* storage optional */ }
  }

  function currentSession() { return S.auth.sessions[S.auth.current] || null; }
  function currentUser() { var s = currentSession(); return s ? s.user : null; }
  function hasRole(role) { var u = currentUser(); return !!u && (u.roles || []).indexOf(role) >= 0; }
  function isMe(name) { var u = currentUser(); return !!u && !!name && u.username.toLowerCase() === String(name).toLowerCase(); }
  function canLead() { return !isStatic() && (!S.auth.multi || hasRole("lead")); }

  function apiRequest(method, path, body) {
    var opts = { method: method, headers: { "Accept": "application/json" } };
    var sess = currentSession();
    if (sess && sess.token) opts.headers["Authorization"] = "Bearer " + sess.token;
    if (body !== undefined) {
      opts.headers["Content-Type"] = "application/json";
      opts.body = JSON.stringify(body);
    }
    // Relative URL: works at "/" and when mounted under a prefix (e.g. /protocols/ inside Zeal).
    return fetch(path.charAt(0) === "/" ? path.slice(1) : path, opts).then(function (res) {
      return res.json().then(function (data) {
        if (res.status === 401 && S.auth.sso) {
          toast("Your session with the host application ended; sign in there again.");
        } else if (res.status === 401 && S.auth.multi && path.indexOf("/api/auth/") !== 0) {
          if (S.auth.current) { delete S.auth.sessions[S.auth.current]; S.auth.current = ""; saveSessions(); }
          renderActor();
          openSignInModal((data && data.error) || "Please sign in.");
        }
        if (!res.ok) {
          var err = new Error((data && data.error) || ("HTTP " + res.status));
          err.status = res.status;
          throw err;
        }
        return data;
      });
    });
  }

  function isStatic() { return S.mode === "static"; }

  function activeStudyIdInt() {
    return S.studyId ? Number(S.studyId) : null;
  }

  function studyById(id) {
    var list = (S.snapshot && S.snapshot.studies) || [];
    for (var i = 0; i < list.length; i++) {
      if (Number(list[i].id) === Number(id)) return list[i];
    }
    return null;
  }

  function deliverableById(id) {
    var list = (S.snapshot && S.snapshot.deliverables) || [];
    for (var i = 0; i < list.length; i++) {
      if (Number(list[i].id) === Number(id)) return list[i];
    }
    return null;
  }

  function filteredDeliverables() {
    var items = (S.snapshot && S.snapshot.deliverables) || [];
    var sid = activeStudyIdInt();
    var q = (S.filters.query || "").trim().toLowerCase();

    var out = items.filter(function (d) {
      if (sid !== null && Number(d.study_id) !== sid) return false;
      if (S.filters.status && d.status !== S.filters.status) return false;
      if (S.filters.type && d.deliverable_type !== S.filters.type) return false;
      if (S.filters.priority && d.priority !== S.filters.priority) return false;
      if (!q) return true;
      var hay = [d.code, d.title, d.template_id, d.topic, d.owner, d.qc_owner, d.milestone_code, d.notes].join(" ").toLowerCase();
      return hay.indexOf(q) >= 0;
    });

    out.sort(function (a, b) {
      var x = a[S.sort.key];
      var y = b[S.sort.key];
      if (x === null || x === undefined) return 1;
      if (y === null || y === undefined) return -1;
      return (x < y ? -1 : x > y ? 1 : 0) * S.sort.dir;
    });
    return out;
  }

  function recomputeLocalDashboard() {
    if (!S.snapshot) return null;
    if (!isStatic() && S.snapshot.dashboard && String(S.snapshot.study_filter || "") === String(S.studyId || "")) {
      return S.snapshot.dashboard;
    }
    var items = (S.snapshot.deliverables || []).filter(function (d) {
      return !S.studyId || Number(d.study_id) === Number(S.studyId);
    });
    var today = (S.snapshot.dashboard && S.snapshot.dashboard.today) || new Date().toISOString().slice(0, 10);
    var total = items.length;
    var done = items.filter(function (d) { return d.status === "Done"; }).length;
    var specLinked = items.filter(function (d) { return d.has_spec; }).length;
    var late = items.filter(function (d) { return d.status !== "Done" && d.due_date && d.due_date < today; });
    var waitingQc = items.filter(function (d) { return d.status === "Ready for QC" || d.status === "In QC"; });
    var blocked = items.filter(function (d) { return d.status === "Blocked"; });

    function countBy(field, cmap) {
      var m = {};
      items.forEach(function (d) {
        var k = d[field] || "(unassigned)";
        m[k] = (m[k] || 0) + 1;
      });
      return Object.keys(m).sort().map(function (k) {
        return { value: k, count: m[k], color: (cmap && cmap[k]) || "" };
      });
    }

    var risks = ["High", "Medium", "Low"];
    var prios = ["High", "Medium", "Low"];
    var cells = risks.map(function (r) {
      return prios.map(function (p) {
        return items.filter(function (d) { return d.status !== "Done" && d.risk === r && d.priority === p; }).length;
      });
    });

    return {
      today: today,
      total: total,
      done: done,
      open: total - done,
      percent: total ? Math.round(1000 * done / total) / 10 : 0,
      spec_linked: specLinked,
      spec_coverage_pct: total ? Math.round(1000 * specLinked / total) / 10 : 0,
      late_count: late.length,
      week_count: 0,
      waiting_qc_count: waitingQc.length,
      blocked_count: blocked.length,
      late: late,
      due_week: [],
      waiting_qc: waitingQc,
      blocked: blocked,
      by: {
        status: countBy("status", STATUS_COLOR),
        type: countBy("deliverable_type"),
        qc_level: countBy("qc_level"),
        milestone: countBy("milestone_code")
      },
      risk_matrix: { rows: risks, cols: prios, cells: cells },
      workload: (S.snapshot.dashboard && S.snapshot.dashboard.workload) || [],
      progress: (S.snapshot.dashboard && S.snapshot.dashboard.progress) || []
    };
  }

  /* ---- Data Loading ---- */
  function loadSnapshot() {
    if (global.__TRACKER_MODE__ === "static" && global.__TRACKER_DATA__) {
      S.mode = "static";
      S.snapshot = global.__TRACKER_DATA__;
      afterSnapshot();
      return Promise.resolve(S.snapshot);
    }
    S.mode = "live";
    var qs = S.studyId ? "?study_id=" + encodeURIComponent(S.studyId) : "";
    var seq = ++S.snapSeq;
    return apiRequest("GET", "/api/snapshot" + qs).then(function (snap) {
      if (seq !== S.snapSeq) return S.snapshot;  // an older request finished late: ignore it
      S.snapshot = snap;
      afterSnapshot();
      return snap;
    }).catch(function (err) {
      toast("Unable to load tracker snapshot: " + err.message);
    });
  }

  function afterSnapshot() {
    var snap = S.snapshot;
    if (!snap) return;

    var badge = $("#pt-mode-badge");
    if (badge) badge.textContent = isStatic() ? "offline snapshot" : "live · r" + snap.revision;
    if (isStatic()) S.auth.multi = !!snap.multi_user;
    S.auth.users = snap.users || [];
    renderActor();

    populateFilterDropdowns();
    populateStudySelector();
    updateBadges();
    renderAllViews();
  }

  function populateStudySelector() {
    var sel = $("#pt-study-select");
    if (!sel || !S.snapshot) return;
    var studies = S.snapshot.studies || [];
    var current = S.studyId;
    // Keep full study list when filtering live by fetching or retaining existing options
    if (!S.studyId || sel.options.length <= 1) {
      sel.innerHTML = '<option value="">All Studies (' + studies.length + ")</option>" +
        studies.map(function (st) {
          return '<option value="' + esc(st.id) + '">' + esc(st.study_code + " \u2014 " + st.title) + "</option>";
        }).join("");
    }
    sel.value = current;
  }

  function populateFilterDropdowns() {
    var meta = (S.snapshot && S.snapshot.meta) || {};
    var stSel = $("#pt-deliv-status");
    if (stSel && stSel.options.length <= 1) {
      (meta.status_options || []).forEach(function (o) {
        var opt = doc.createElement("option");
        opt.value = o.value;
        opt.textContent = o.value;
        stSel.appendChild(opt);
      });
    }
    var tySel = $("#pt-deliv-type");
    if (tySel && tySel.options.length <= 1) {
      (meta.deliverable_types || []).forEach(function (t) {
        var opt = doc.createElement("option");
        opt.value = t;
        opt.textContent = t;
        tySel.appendChild(opt);
      });
    }
    var prSel = $("#pt-deliv-priority");
    if (prSel && prSel.options.length <= 1) {
      (meta.priorities || []).forEach(function (p) {
        var opt = doc.createElement("option");
        opt.value = p;
        opt.textContent = p;
        prSel.appendChild(opt);
      });
    }
  }

  function updateBadges() {
    if (!S.snapshot) return;
    var bDel = $("#pt-badge-deliverables");
    var bCat = $("#pt-badge-catalog");
    var bSt = $("#pt-badge-studies");
    if (bDel) bDel.textContent = String(filteredDeliverables().length);
    if (bCat) bCat.textContent = String((S.snapshot.catalog || []).length);
    if (bSt) bSt.textContent = String((S.snapshot.studies || []).length);
    var bFl = $("#pt-badge-flags");
    if (bFl) bFl.textContent = String(studyFlags().length);
  }

  function renderAllViews() {
    renderDeliverablesTable();
    renderDeliverableDrawer();
    if (S.catalogCtrl && S.snapshot) {
      S.catalogCtrl.setData(S.snapshot.catalog || [], S.snapshot.catalog_facets || null);
    }
    renderStudiesView();
    renderSpecsMatrix();
    renderProtocolsView();
    if (S.dashboardCtrl) {
      S.dashboardCtrl.render(recomputeLocalDashboard());
    }
  }

  /* ---- Deliverables Table View ---- */
  function pill(val, color) {
    if (!val) return "";
    return '<span class="zt-pill zt-c-' + esc(color || "grey") + '">' + esc(val) + "</span>";
  }

  function scoreBadge(val) {
    if (!val) return '<span class="pt-score pt-score-bad">No spec</span>';
    var cls = val.valid && val.score >= 85 ? "pt-score-ok" : (val.valid ? "pt-score-warn" : "pt-score-bad");
    return '<span class="pt-score ' + cls + '">' + esc(val.score) + "%</span>";
  }

  function renderDeliverablesTable() {
    var wrap = $("#pt-deliv-grid");
    if (!wrap || !S.snapshot) return;
    var rows = filteredDeliverables();
    var vals = S.snapshot.validations || {};
    var today = (S.snapshot.dashboard && S.snapshot.dashboard.today) || new Date().toISOString().slice(0, 10);

    var cols = [
      { key: "code", label: "Code", width: 145 },
      { key: "title", label: "Deliverable Title", width: 280 },
      { key: "deliverable_type", label: "Type", width: 92 },
      { key: "template_id", label: "Template", width: 120 },
      { key: "status", label: "Status", width: 132 },
      { key: "priority", label: "Priority", width: 92 },
      { key: "risk", label: "Risk", width: 86 },
      { key: "milestone_code", label: "Milestone", width: 108 },
      { key: "due_date", label: "Due", width: 106 },
      { key: "owner", label: "Owner Placeholder", width: 185 },
      { key: "has_spec", label: "Spec", width: 88 }
    ];

    var thead = "<thead><tr><th class=\"zt-rn\">#</th>" + cols.map(function (c) {
      var arrow = S.sort.key === c.key ? (S.sort.dir > 0 ? " \u25b4" : " \u25be") : "";
      return '<th data-sort="' + esc(c.key) + '" style="width:' + c.width + 'px;min-width:' + c.width + 'px">' + esc(c.label) + arrow + "</th>";
    }).join("") + "</tr></thead>";

    var tbody = "<tbody>" + (rows.length ? rows.map(function (d) {
      var sel = Number(S.selectedDeliverableId) === Number(d.id);
      var late = d.status !== "Done" && d.due_date && d.due_date < today;
      var cls = (d.status === "Done" ? "zt-done " : "") + (sel ? "zt-selected-row" : "");
      return (
        '<tr data-deliv-id="' + esc(d.id) + '" class="' + cls.trim() + '">' +
          '<th class="zt-rn">' + esc(d.id) + "</th>" +
          '<td class="' + (sel ? "zt-sel" : "") + '"><span class="zt-out">' + esc(d.code) + "</span></td>" +
          '<td title="' + esc(d.title) + '">' + esc(d.title) + "</td>" +
          "<td>" + esc(d.deliverable_type) + "</td>" +
          '<td><span class="zt-out">' + esc(d.template_id || "-") + "</span></td>" +
          "<td>" + pill(d.status, STATUS_COLOR[d.status]) + "</td>" +
          "<td>" + pill(d.priority, PRIORITY_COLOR[d.priority]) + "</td>" +
          "<td>" + pill(d.risk, RISK_COLOR[d.risk]) + "</td>" +
          "<td>" + (d.milestone_code ? '<span class="zt-chip">' + esc(d.milestone_code) + "</span>" : "") + "</td>" +
          '<td class="zt-t-date">' + (d.due_date ? '<span class="' + (late ? "zt-late" : "") + '">' + esc(d.due_date) + "</span>" : "") + "</td>" +
          '<td title="' + esc(d.owner) + '">' + esc(d.owner || "-") + "</td>" +
          "<td>" + scoreBadge(vals[d.id] || vals[String(d.id)]) + "</td>" +
        "</tr>"
      );
    }).join("") : '<tr><td class="zt-empty" colspan="' + (cols.length + 1) + '">No deliverables match the current filters.</td></tr>') + "</tbody>";

    wrap.innerHTML = '<table class="zt-grid"><colgroup><col style="width:52px">' +
      cols.map(function (c) { return '<col style="width:' + c.width + 'px">'; }).join("") +
      "</colgroup>" + thead + tbody + "</table>";

    var cnt = $("#pt-deliv-count");
    if (cnt) {
      var total = (S.snapshot.deliverables || []).length;
      cnt.textContent = rows.length + (rows.length !== total ? " of " + total : "") + " deliverables";
    }
    updateBadges();
  }

  /* ---- Deliverable & Spec Inspector Drawer ---- */
  function renderDeliverableDrawer() {
    var split = $("#pt-tracker-split");
    var drawer = $("#pt-deliv-drawer");
    if (!split || !drawer) return;

    var d = S.selectedDeliverableId ? deliverableById(S.selectedDeliverableId) : null;
    if (!d) {
      drawer.hidden = true;
      split.classList.add("pt-no-drawer");
      return;
    }

    drawer.hidden = false;
    split.classList.remove("pt-no-drawer");

    var spec = (S.snapshot.specs || {})[d.id] || (S.snapshot.specs || {})[String(d.id)] || null;
    var val = (S.snapshot.validations || {})[d.id] || (S.snapshot.validations || {})[String(d.id)] || null;
    var transitions = ((S.snapshot.meta && S.snapshot.meta.valid_transitions) || {})[d.status] || [];
    if (S.auth.multi) {
      // QC-controlled statuses are reached only through the sign-off workflow (server-enforced too).
      transitions = transitions.filter(function (st) { return !QC_CONTROLLED[st]; });
    }
    var canMove = !isStatic() && (!S.auth.multi || hasRole("lead") || isMe(d.owner));
    var audit = (S.snapshot.audit_log || []).filter(function (e) {
      return e.entity_type === "deliverable" && String(e.entity_id) === String(d.id);
    }).slice(0, 12);

    var transBtns = transitions.map(function (st) {
      return '<button type="button" class="zl-btn zl-btn-sm" data-transition="' + esc(st) + '">\u2192 ' + esc(st) + "</button>";
    }).join("");

    var issuesHtml = (val && val.issues && val.issues.length)
      ? val.issues.map(function (iss) {
          return '<div class="pt-issue pt-issue-' + esc(iss.severity) + '"><b>' + esc(iss.code) + ":</b> " + esc(iss.message) + "</div>";
        }).join("")
      : '<div class="pt-issue" style="background:var(--zl-accent-soft);color:var(--zl-accent-ink)">Specification passes all v1 validation checks.</div>';

    var specHtml = spec
      ? '<div class="pt-field"><b>Version</b><span>' + esc(spec.spec_version) + ' \u00b7 Shell: <code>' + esc(spec.shell_reference || "-") + "</code></span></div>" +
        '<div class="pt-field"><b>Population</b><span>' + esc(spec.population || "-") + "</span></div>" +
        '<div class="pt-field"><b>Filter</b><code>' + esc(spec.population_filter || "-") + "</code></div>" +
        '<div class="pt-field"><b>Datasets</b><div class="pt-tpl-meta">' + (spec.datasets || []).map(function (ds) { return '<span class="pt-tag">' + esc(ds) + "</span>"; }).join("") + "</div></div>" +
        '<div class="pt-field"><b>Analysis Method</b><span>' + esc(spec.analysis_method || "-") + "</span></div>"
      : '<p class="zt-muted">No specification metadata linked yet.</p>';

    var histHtml = audit.length
      ? '<ul class="pt-hist-list">' + audit.map(function (ev) {
          var delta = ev.field_name ? ev.field_name + ": " + JSON.stringify(ev.old_value) + " \u2192 " + JSON.stringify(ev.new_value) : ev.action;
          return "<li><b>" + esc(ev.action) + "</b> \u00b7 " + esc(ev.actor) + "<br><code>" + esc(delta) + "</code><br><span class=\"zt-muted\">" + esc(ev.timestamp) + "</span></li>";
        }).join("") + "</ul>"
      : '<p class="zt-muted">No recorded audit events.</p>';

    drawer.innerHTML =
      '<div class="pt-drawer-head">' +
        '<div><span class="zt-out">' + esc(d.code) + "</span><h2>" + esc(d.title) + "</h2></div>" +
        '<button type="button" class="zl-btn zl-btn-sm" id="pt-close-drawer">&times;</button>' +
      "</div>" +
      '<div class="pt-drawer-body">' +
        '<div style="display:flex;gap:6px;flex-wrap:wrap;align-items:center">' +
          pill(d.status, STATUS_COLOR[d.status]) +
          pill(d.priority, PRIORITY_COLOR[d.priority]) +
          pill(d.risk + " risk", RISK_COLOR[d.risk]) +
          scoreBadge(val) +
        "</div>" +
        (canMove && transitions.length ? '<div><div class="zt-muted" style="margin-bottom:6px">Workflow Transitions</div><div style="display:flex;gap:6px;flex-wrap:wrap">' + transBtns + "</div></div>" : "") +
        assignmentHtml(d) +
        flagsForDeliverableHtml(d) +
        '<section class="pt-qc" id="pt-qc-panel" data-deliv="' + esc(d.id) + '" aria-label="QC sign-off">' + qcPanelHtml(d, S.qc[d.id] || null) + "</section>" +
        '<div class="pt-field-row">' +
          '<div class="pt-field"><b>Milestone</b><span>' + esc(d.milestone_code || "-") + "</span></div>" +
          '<div class="pt-field"><b>Due Date</b><span>' + esc(d.due_date || "-") + "</span></div>" +
        "</div>" +
        '<hr style="border:0;border-top:1px solid var(--zl-line);margin:2px 0">' +
        '<div style="display:flex;align-items:center;justify-content:space-between">' +
          '<h3 style="margin:0;font-size:13.5px">Specification Metadata</h3>' +
          (isStatic() || (S.auth.multi && !hasRole("lead") && !isMe(d.owner)) ? "" : '<div style="display:flex;gap:6px"><button type="button" class="zl-btn zl-btn-sm" data-spec-edit="' + esc(d.id) + '">' + (spec ? "Edit Spec" : "+ Link Spec") + "</button></div>") +
        "</div>" +
        specHtml +
        issuesHtml +
        '<hr style="border:0;border-top:1px solid var(--zl-line);margin:2px 0">' +
        '<h3 style="margin:0;font-size:13.5px">Audit History</h3>' +
        histHtml +
      "</div>";
    refreshQcPanel(d.id);
  }

  /* ======================================================================================
   * Multi-user: actor switcher, sign-in, users, assignments
   * ====================================================================================== */
  function initials(name) {
    var parts = String(name || "?").split(/[^A-Za-z0-9]+/).filter(Boolean);
    return ((parts[0] || "?").charAt(0) + (parts[1] || "").charAt(0)).toUpperCase();
  }

  function roleBadges(roles) {
    return (roles || []).map(function (r) { return '<span class="zt-role zt-role-' + esc(r) + '">' + esc(r) + "</span>"; }).join(" ");
  }

  function applyRoleVisibility() {
    $$("[data-requires=lead]").forEach(function (el) { el.hidden = !canLead(); });
    $$("[data-requires=live]").forEach(function (el) { el.hidden = isStatic(); });
  }

  /* Raw (non-JSON) download through the same auth + relative-URL rules as apiRequest. */
  function apiBlob(path) {
    var headers = {};
    var sess = currentSession();
    if (sess && sess.token) headers["Authorization"] = "Bearer " + sess.token;
    return fetch(path.charAt(0) === "/" ? path.slice(1) : path, { headers: headers }).then(function (res) {
      if (!res.ok) throw new Error("HTTP " + res.status);
      return res.blob();
    });
  }

  var SYNTHETIC = { docs: null };

  function loadSyntheticList() {
    if (isStatic()) return Promise.resolve([]);
    if (SYNTHETIC.docs) return Promise.resolve(SYNTHETIC.docs);
    return apiRequest("GET", "/api/synthetic").then(function (res) { SYNTHETIC.docs = res.documents; return res.documents; });
  }

  function renderSyntheticCard() {
    var box = $("#pt-synthetic");
    if (!box || isStatic() || (S.auth.multi && !currentUser())) return;
    loadSyntheticList().then(function (docs) {
      box.innerHTML = '<h3>Synthetic test documents</h3>' +
        '<p class="zt-muted">Fictitious ACME-ONC-402 Protocol &amp; SAP, v1 and v2 amendment, as Markdown and Word. ' +
        "Import them in the numbered order to see a v1-vs-v2 diff and impact flags.</p>" +
        '<ol class="pt-syn-list">' + docs.map(function (d) {
          return '<li><span class="pt-version-tag pt-doc-' + esc(d.document_type) + '">' + esc(d.order) + ". " +
            esc(d.document_type === "sap" ? "SAP" : "Protocol") + " " + esc(d.version) + "</span> " +
            '<button type="button" class="zt-link" data-syn-download="' + esc(d.name) + '">' + esc(d.format === "docx" ? ".docx" : ".md") + "</button>" +
            ' <span class="zt-muted">' + esc(Math.round(d.size / 102.4) / 10) + " KB</span></li>";
        }).join("") + "</ol>";
    }).catch(function () { box.innerHTML = ""; });
  }

  function renderActor() {
    var el = $("#pt-actor");
    if (!el) return;
    if (isStatic()) {
      el.innerHTML = '<span class="pt-actor-mode">Read-only snapshot</span>';
    } else if (!S.auth.multi) {
      el.innerHTML = '<span class="pt-actor-mode" title="No accounts yet: every change is attributed to a free-text actor">Single-user mode</span>' +
        '<button type="button" class="zl-btn zl-btn-sm" id="pt-enable-multi">Enable multi-user\u2026</button>';
    } else if (S.auth.sso) {
      var su = currentUser();
      el.innerHTML = su
        ? '<span class="pt-actor-btn pt-actor-sso" title="Signed in through the host application">' +
          '<span class="pt-avatar" aria-hidden="true">' + esc(initials(su.username)) + "</span>" +
          '<span class="pt-actor-name" id="pt-actor-name">' + esc(su.username) + "</span>" + roleBadges(su.roles) +
          '<span class="zt-muted">via host</span></span>'
        : '<span class="pt-actor-mode">Not a tracker user: ask a lead for access</span>';
    } else if (!currentUser()) {
      el.innerHTML = '<button type="button" class="zl-btn zl-btn-sm zl-btn-primary" id="pt-signin-btn">Sign in</button>';
    } else {
      var u = currentUser();
      el.innerHTML = '<button type="button" class="pt-actor-btn" id="pt-actor-btn" aria-haspopup="menu" aria-expanded="false" title="Switch actor">' +
        '<span class="pt-avatar" aria-hidden="true">' + esc(initials(u.username)) + "</span>" +
        '<span class="pt-actor-name" id="pt-actor-name">' + esc(u.username) + "</span>" + roleBadges(u.roles) + "</button>";
    }
    applyRoleVisibility();
  }

  function closeActorMenu() {
    var m = $("#pt-actor-menu");
    if (m && m.parentNode) m.parentNode.removeChild(m);
    var b = $("#pt-actor-btn");
    if (b) b.setAttribute("aria-expanded", "false");
  }

  function openActorMenu() {
    closeActorMenu();
    var btn = $("#pt-actor-btn");
    if (!btn) return;
    var rect = btn.getBoundingClientRect();
    var menu = doc.createElement("div");
    menu.className = "zt-menu pt-actor-menu";
    menu.id = "pt-actor-menu";
    menu.setAttribute("role", "menu");
    menu.style.top = (rect.bottom + 6) + "px";
    menu.style.right = Math.max(8, global.innerWidth - rect.right) + "px";
    var others = Object.keys(S.auth.sessions).filter(function (n) { return n !== S.auth.current; });
    var html = '<div class="pt-menu-head">Acting as <b>' + esc(S.auth.current) + "</b></div>";
    html += others.map(function (n) {
      return '<button type="button" role="menuitem" data-switch-actor="' + esc(n) + '">Switch to ' + esc(n) + " " + roleBadges(S.auth.sessions[n].user.roles) + "</button>";
    }).join("");
    html += '<button type="button" role="menuitem" data-actor-cmd="signin">Sign in as another user\u2026</button><hr>';
    if (hasRole("lead")) html += '<button type="button" role="menuitem" data-actor-cmd="users">Manage users\u2026</button>';
    html += '<button type="button" role="menuitem" data-actor-cmd="password">Change password\u2026</button>';
    html += '<button type="button" role="menuitem" data-actor-cmd="signout">Sign out ' + esc(S.auth.current) + "</button>";
    menu.innerHTML = html;
    doc.body.appendChild(menu);
    btn.setAttribute("aria-expanded", "true");
    menu.addEventListener("click", function (ev) {
      var sw = ev.target.closest("[data-switch-actor]");
      var cmd = ev.target.closest("[data-actor-cmd]");
      closeActorMenu();
      if (sw) { switchActor(sw.getAttribute("data-switch-actor")); return; }
      if (!cmd) return;
      var c = cmd.getAttribute("data-actor-cmd");
      if (c === "signin") openSignInModal("");
      else if (c === "users") openUsersModal();
      else if (c === "password") openChangePasswordModal();
      else if (c === "signout") signOut();
    });
  }

  function switchActor(name) {
    if (!S.auth.sessions[name]) return;
    S.auth.current = name;
    S.qc = {};
    saveSessions();
    renderActor();
    toast("Now acting as " + name);
    loadSnapshot();
  }

  function rememberSession(res) {
    S.auth.sessions[res.user.username] = { token: res.token, user: res.user, expires_at: res.expires_at };
    S.auth.current = res.user.username;
    S.auth.multi = true;
    S.qc = {};
    saveSessions();
  }

  function signOut() {
    var name = S.auth.current;
    apiRequest("POST", "/api/auth/logout").catch(function () { return null; }).then(function () {
      delete S.auth.sessions[name];
      S.auth.current = Object.keys(S.auth.sessions)[0] || "";
      saveSessions();
      renderActor();
      toast("Signed out " + name);
      if (S.auth.current) loadSnapshot(); else openSignInModal("");
    });
  }

  function formMsg(text, bad) {
    var m = $("#pt-form-msg");
    if (m) { m.textContent = text || ""; m.className = "zt-msg" + (bad ? " zt-bad" : ""); }
  }

  function openSignInModal(message) {
    if (isStatic() || S.auth.sso) return;
    var known = Object.keys(S.auth.sessions);
    var body =
      (known.length ? '<p class="zt-muted">Signed in on this tab: ' + known.map(esc).join(", ") + "</p>" : "") +
      '<label class="pt-field">Username<input class="zl-input" id="si-user" autocomplete="username" placeholder="prog-01@example.com"></label>' +
      '<label class="pt-field">Password<input class="zl-input" id="si-pass" type="password" autocomplete="current-password"></label>' +
      '<div class="zt-msg" id="pt-form-msg" role="alert"></div>';
    openModal("Sign in to the tracker", body,
      '<button type="button" class="zl-btn" id="si-cancel">Cancel</button>' +
      '<button type="button" class="zl-btn zl-btn-primary" id="si-go">Sign in</button>',
      function () {
        formMsg(message, !!message);
        $("#si-cancel").onclick = closeModal;
        var go = function () {
          apiRequest("POST", "/api/auth/login", { username: $("#si-user").value.trim(), password: $("#si-pass").value })
            .then(function (res) {
              rememberSession(res);
              closeModal();
              renderActor();
              toast("Signed in as " + res.user.username);
              loadSnapshot();
            })
            .catch(function (err) { formMsg(err.message, true); $("#si-pass").value = ""; });
        };
        $("#si-go").onclick = go;
        $("#si-pass").addEventListener("keydown", function (ev) { if (ev.key === "Enter") go(); });
        $("#si-user").focus();
      });
  }

  function openBootstrapModal() {
    var body =
      '<p class="zt-muted">Creates the first <b>lead</b> account. From then on every action needs a signed-in user, ' +
      "QC states are reached only through programmer/validator sign-off, and this cannot be switched back.</p>" +
      '<label class="pt-field">Lead username<input class="zl-input" id="bs-user" placeholder="lead@example.com"></label>' +
      '<label class="pt-field">Display name<input class="zl-input" id="bs-name"></label>' +
      '<label class="pt-field">Password (min. 10 characters)<input class="zl-input" id="bs-pass" type="password" autocomplete="new-password"></label>' +
      '<label class="pt-field">Repeat password<input class="zl-input" id="bs-pass2" type="password" autocomplete="new-password"></label>' +
      '<div class="zt-msg" id="pt-form-msg" role="alert"></div>';
    openModal("Enable multi-user mode", body,
      '<button type="button" class="zl-btn" id="bs-cancel">Cancel</button>' +
      '<button type="button" class="zl-btn zl-btn-primary" id="bs-go">Create lead &amp; enable</button>',
      function () {
        $("#bs-cancel").onclick = closeModal;
        $("#bs-go").onclick = function () {
          if ($("#bs-pass").value !== $("#bs-pass2").value) { formMsg("Passwords do not match.", true); return; }
          apiRequest("POST", "/api/auth/bootstrap", {
            username: $("#bs-user").value.trim(), display_name: $("#bs-name").value.trim(), password: $("#bs-pass").value
          }).then(function (res) {
            rememberSession(res);
            closeModal();
            renderActor();
            toast("Multi-user mode enabled; signed in as " + res.user.username);
            loadSnapshot();
          }).catch(function (err) { formMsg(err.message, true); });
        };
      });
  }

  function openChangePasswordModal() {
    var body =
      '<label class="pt-field">Current password<input class="zl-input" id="pw-cur" type="password" autocomplete="current-password"></label>' +
      '<label class="pt-field">New password (min. 10 characters)<input class="zl-input" id="pw-new" type="password" autocomplete="new-password"></label>' +
      '<div class="zt-msg" id="pt-form-msg" role="alert"></div>';
    openModal("Change password \u2014 " + S.auth.current, body,
      '<button type="button" class="zl-btn" id="pw-cancel">Cancel</button><button type="button" class="zl-btn zl-btn-primary" id="pw-go">Change</button>',
      function () {
        $("#pw-cancel").onclick = closeModal;
        $("#pw-go").onclick = function () {
          var name = S.auth.current;
          apiRequest("POST", "/api/auth/password", { current_password: $("#pw-cur").value, new_password: $("#pw-new").value })
            .then(function () {
              delete S.auth.sessions[name];
              S.auth.current = "";
              saveSessions();
              closeModal();
              renderActor();
              openSignInModal("Password changed; all sessions of " + name + " were signed out.");
            })
            .catch(function (err) { formMsg(err.message, true); });
        };
      });
  }

  function openUsersModal() {
    apiRequest("GET", "/api/users").then(function (res) {
      var roles = res.roles || ["programmer", "validator", "lead"];
      var rows = res.users.map(function (u) {
        return '<tr data-user-row="' + esc(u.username) + '"' + (u.active ? "" : ' class="zt-off"') + ">" +
          "<td><b>" + esc(u.username) + '</b><div class="zt-muted">' + esc(u.display_name) + "</div></td>" +
          "<td>" + roles.map(function (r) {
            return '<label class="zt-check"><input type="checkbox" data-role="' + esc(r) + '"' + (u.roles.indexOf(r) >= 0 ? " checked" : "") + "> " + esc(r) + "</label>";
          }).join(" ") + "</td>" +
          '<td><label class="zt-check"><input type="checkbox" data-active' + (u.active ? " checked" : "") + "> active</label></td>" +
          '<td><button type="button" class="zl-btn zl-btn-sm" data-user-save="' + esc(u.username) + '">Save</button></td></tr>';
      }).join("");
      var body =
        '<table class="zt-table"><thead><tr><th>User</th><th>Roles</th><th>Status</th><th></th></tr></thead><tbody>' + rows + "</tbody></table>" +
        '<h4>Add user</h4><div class="pt-field-row">' +
        '<label class="pt-field">Username<input class="zl-input" id="nu-user" placeholder="prog-01@example.com"></label>' +
        '<label class="pt-field">Display name<input class="zl-input" id="nu-name"></label></div>' +
        '<label class="pt-field">Initial password (min. 10 characters)<input class="zl-input" id="nu-pass" type="password" autocomplete="new-password"></label>' +
        '<div>' + roles.map(function (r) { return '<label class="zt-check"><input type="checkbox" data-new-role="' + esc(r) + '"> ' + esc(r) + "</label>"; }).join(" ") + "</div>" +
        '<div class="zt-msg" id="pt-form-msg" role="alert"></div>';
      openModal("Users & roles", body,
        '<button type="button" class="zl-btn" id="nu-close">Close</button><button type="button" class="zl-btn zl-btn-primary" id="nu-add">Add user</button>',
        function () {
          $("#nu-close").onclick = closeModal;
          $("#nu-add").onclick = function () {
            var picked = $$("[data-new-role]").filter(function (c) { return c.checked; }).map(function (c) { return c.getAttribute("data-new-role"); });
            apiRequest("POST", "/api/users", {
              username: $("#nu-user").value.trim(), display_name: $("#nu-name").value.trim(), password: $("#nu-pass").value, roles: picked
            }).then(function (r) { toast("Created " + r.user.username); loadSnapshot(); openUsersModal(); })
              .catch(function (err) { formMsg(err.message, true); });
          };
          $("#pt-modal-body").onclick = function (ev) {
            var save = ev.target.closest("[data-user-save]");
            if (!save) return;
            var tr = save.closest("tr");
            var picked = $$("[data-role]", tr).filter(function (c) { return c.checked; }).map(function (c) { return c.getAttribute("data-role"); });
            apiRequest("PATCH", "/api/users/" + encodeURIComponent(save.getAttribute("data-user-save")), {
              roles: picked, active: $("[data-active]", tr).checked
            }).then(function (r) { toast("Updated " + r.user.username); loadSnapshot(); openUsersModal(); })
              .catch(function (err) { formMsg(err.message, true); });
          };
        });
    }).catch(function (err) { toast(err.message); });
  }

  function userOptions(role, selected) {
    var users = (S.auth.users || []).filter(function (u) { return u.active && (u.roles || []).indexOf(role) >= 0; });
    var names = users.map(function (u) { return u.username; });
    var opts = '<option value="">(unassigned)</option>' + users.map(function (u) {
      return '<option value="' + esc(u.username) + '"' + (isSameName(u.username, selected) ? " selected" : "") + ">" + esc(u.username) + "</option>";
    }).join("");
    if (selected && !names.some(function (n) { return isSameName(n, selected); })) {
      opts += '<option value="' + esc(selected) + '" selected>' + esc(selected) + " (not a " + esc(role) + ")</option>";
    }
    return opts;
  }

  function isSameName(a, b) { return String(a || "").toLowerCase() === String(b || "").toLowerCase(); }

  function assignmentHtml(d) {
    if (S.auth.multi && hasRole("lead") && !isStatic()) {
      return '<div class="pt-field-row">' +
          '<label class="pt-field">Owner (programmer)<select class="zl-select" id="pt-assign-owner">' + userOptions("programmer", d.owner) + "</select></label>" +
          '<label class="pt-field">Validator (QC owner)<select class="zl-select" id="pt-assign-qc">' + userOptions("validator", d.qc_owner) + "</select></label>" +
        "</div>" +
        '<div><button type="button" class="zl-btn zl-btn-sm" data-assign-save="' + esc(d.id) + '">Save assignment</button>' +
        ' <span class="zt-muted">The validator can never be the owner.</span></div>';
    }
    var multi = S.auth.multi;
    return '<div class="pt-field-row">' +
        '<div class="pt-field"><b>' + (multi ? "Owner (programmer)" : "Owner") + "</b><span>" + esc(d.owner || "(unassigned)") + "</span></div>" +
        '<div class="pt-field"><b>' + (multi ? "Validator (QC owner)" : "QC Placeholder") + "</b><span>" + esc(d.qc_owner || "(unassigned)") + "</span></div>" +
      "</div>";
  }

  /* ======================================================================================
   * Impact flags
   * ====================================================================================== */
  function studyFlags() {
    var all = (S.snapshot && S.snapshot.flags) || [];
    var sid = activeStudyIdInt();
    return sid === null ? all : all.filter(function (f) { return Number(f.study_id) === sid; });
  }

  function canResolveFlag(f) {
    if (isStatic()) return false;
    if (!S.auth.multi || hasRole("lead")) return true;
    var d = deliverableById(f.deliverable_id);
    return !!d && isMe(d.owner);
  }

  function flagRowHtml(f, withCode) {
    return '<li class="pt-flag" data-flag-id="' + esc(f.id) + '">' +
      '<div class="pt-flag-head">' + pill(f.flag_type, FLAG_COLOR[f.flag_type]) +
        (withCode ? ' <button type="button" class="zt-link" data-open-deliv="' + esc(f.deliverable_id) + '">' + esc(f.deliverable_code) + "</button>" : "") +
        ' <span class="pt-lvl pt-lvl-' + esc(f.impact) + '">' + esc(f.impact) + "</span>" +
        '<span class="zt-grow"></span>' +
        (canResolveFlag(f) ? '<button type="button" class="zl-btn zl-btn-sm" data-flag-resolve="' + esc(f.id) + '">Resolve</button>' : "") +
      "</div>" +
      '<ul class="pt-flag-reasons">' + (f.reasons || []).map(function (r) { return "<li>" + esc(r) + "</li>"; }).join("") + "</ul>" +
    "</li>";
  }

  function flagsForDeliverableHtml(d) {
    var flags = ((S.snapshot && S.snapshot.flags) || []).filter(function (f) { return Number(f.deliverable_id) === Number(d.id); });
    if (!flags.length) return "";
    return '<section class="pt-flags-inline" aria-label="Open impact flags"><h3>Open impact flags</h3><ul class="pt-flag-list">' +
      flags.map(function (f) { return flagRowHtml(f, false); }).join("") + "</ul></section>";
  }

  function resolveFlagPrompt(flagId) {
    promptModal("Resolve impact flag #" + flagId, [{ id: "note", label: "Resolution note (audited)", type: "textarea", required: true }],
      "Resolve", function (v) {
        return apiRequest("POST", "/api/flags/resolve", { ids: [Number(flagId)], note: v.note }).then(function () {
          toast("Flag #" + flagId + " resolved");
          loadSnapshot();
        });
      });
  }

  /* ======================================================================================
   * QC sign-off panel (drawer)
   * ====================================================================================== */
  function qcPanelHtml(d, qc) {
    var head = '<h3>QC Sign-Off</h3>';
    if (isStatic()) {
      var sum = ((S.snapshot && S.snapshot.qc) || {})[String(d.id)];
      if (!sum || !sum.signatures.length) return head + '<p class="zt-muted">No e-signatures recorded.</p>';
      return head + '<ul class="pt-sig-list">' + sum.signatures.map(function (sg) {
        return '<li class="pt-sig">' + pill(sg.role, sg.role === "programmer" ? "teal" : "mint") + " <b>" + esc(sg.username) + "</b> cycle " + esc(sg.cycle) +
          ' <span class="zt-muted">' + esc(fmtTime(sg.signed_at)) + " \u00b7 " + esc(sg.status) + "</span></li>";
      }).join("") + "</ul>" + (sum.open_findings ? '<p class="zt-bad">' + esc(sum.open_findings) + " QC finding(s) not closed</p>" : "");
    }
    if (!S.auth.multi) {
      return head + '<p class="zt-muted">Programmer / validator dual-signature QC sign-off is available in multi-user mode.</p>' +
        (canLead() ? '<button type="button" class="zl-btn zl-btn-sm" data-enable-multi="1">Enable multi-user\u2026</button>' : "");
    }
    if (!qc) return head + '<p class="zt-muted">Loading QC status\u2026</p>';
    var acts = qc.actions || [];
    var can = function (a) { return acts.indexOf(a) >= 0; };
    var sigs = qc.signatures.length ? '<ul class="pt-sig-list">' + qc.signatures.map(function (sg) {
      return '<li class="pt-sig" title="' + esc(sg.meaning) + '">' + pill(sg.signer_role, sg.signer_role === "programmer" ? "teal" : "mint") +
        " <b>" + esc(sg.username) + "</b> cycle " + esc(sg.cycle) + ' <span class="zt-muted">' + esc(fmtTime(sg.signed_at)) + "</span>" +
        (sg.status !== "valid" ? ' <span class="pt-lvl pt-lvl-removed">' + esc(sg.status) + "</span>" : "") + "</li>";
    }).join("") + "</ul>" : '<p class="zt-muted">No e-signatures yet.</p>';
    var items = qc.checklist.length ? '<ul class="pt-check-list">' + qc.checklist.map(function (it) {
      var btns = can("check") ? ["pass", "fail", "na"].map(function (r) {
        return '<button type="button" class="zl-btn zl-btn-sm' + (it.result === r ? " zb-on" : "") + '" data-qc-check="' + esc(it.item_key) + '" data-result="' + r + '">' + r + "</button>";
      }).join("") : "";
      return '<li class="pt-check" data-item="' + esc(it.item_key) + '"><span class="pt-check-res pt-res-' + esc(it.result) + '">' + esc(it.result) + "</span>" +
        '<span class="pt-check-text">' + esc(it.text) + (it.comment ? '<br><span class="zt-muted">' + esc(it.comment) + "</span>" : "") + "</span>" +
        '<span class="pt-check-btns">' + btns + "</span></li>";
    }).join("") + "</ul>" : "";
    var finds = qc.findings.length ? '<ul class="pt-finding-list">' + qc.findings.map(function (f) {
      var b = "";
      if (f.status === "open" && can("resolve_finding")) b += '<button type="button" class="zl-btn zl-btn-sm" data-finding="resolve" data-finding-id="' + esc(f.id) + '">Resolve</button>';
      if (f.status === "resolved" && can("close_finding")) {
        b += '<button type="button" class="zl-btn zl-btn-sm" data-finding="close" data-finding-id="' + esc(f.id) + '">Verify</button>' +
             '<button type="button" class="zl-btn zl-btn-sm" data-finding="reopen" data-finding-id="' + esc(f.id) + '">Reopen</button>';
      }
      return '<li class="pt-finding">' + pill(f.severity, f.severity === "minor" ? "violet" : "crimson") + " " + pill(f.status, f.status === "closed" ? "mint" : "grey") +
        " <b>#" + esc(f.id) + "</b> " + esc(f.description) + (f.resolution ? '<div class="zt-muted">Resolution: ' + esc(f.resolution) + "</div>" : "") +
        '<div class="pt-finding-btns">' + b + "</div></li>";
    }).join("") + "</ul>" : "";
    var blockers = (qc.gate_blockers || []).length
      ? '<div class="pt-issue pt-issue-warning" id="pt-qc-blockers"><b>Approval blocked:</b><ul>' + qc.gate_blockers.map(function (x) { return "<li>" + esc(x) + "</li>"; }).join("") + "</ul></div>"
      : "";
    var me = currentUser();
    var validatorHere = me && isSameName(me.username, qc.qc_owner) && (me.roles || []).indexOf("validator") >= 0 && qc.status === "In QC";
    var buttons = "";
    if (can("submit")) buttons += '<button type="button" class="zl-btn zl-btn-sm zl-btn-primary" data-qc-action="submit">Sign &amp; submit for QC</button>';
    if (can("start")) buttons += '<button type="button" class="zl-btn zl-btn-sm zl-btn-primary" data-qc-action="start">Start QC</button>';
    if (can("raise_finding")) buttons += '<button type="button" class="zl-btn zl-btn-sm" data-qc-action="finding">+ Finding</button>';
    if (can("reject")) buttons += '<button type="button" class="zl-btn zl-btn-sm" data-qc-action="reject">Reject</button>';
    if (validatorHere) {
      buttons += '<button type="button" class="zl-btn zl-btn-sm zl-btn-primary" data-qc-action="approve"' +
        (can("approve") ? "" : ' disabled title="' + esc((qc.gate_blockers || []).join("; ")) + '"') + ">Approve &amp; sign</button>";
    }
    return head +
      '<div class="zt-muted">Cycle ' + esc(qc.cycle || "-") + " \u00b7 owner " + esc(qc.owner || "-") + " \u00b7 validator " + esc(qc.qc_owner || "-") + "</div>" +
      sigs + items + finds + blockers +
      (buttons ? '<div class="pt-qc-actions">' + buttons + "</div>" : "");
  }

  function setQc(did, qc) {
    S.qcSeq++;  // invalidates any QC read still in flight
    S.qc[did] = qc;
  }

  function refreshQcPanel(did) {
    if (isStatic() || !S.auth.multi || !currentSession()) return;
    var seq = ++S.qcSeq;
    apiRequest("GET", "/api/deliverables/" + did + "/qc").then(function (res) {
      if (seq !== S.qcSeq) return;  // stale: a newer read or a write happened meanwhile
      S.qc[did] = res.qc;
      var panel = $("#pt-qc-panel");
      var d = deliverableById(did);
      if (panel && d && Number(panel.getAttribute("data-deliv")) === Number(did)) panel.innerHTML = qcPanelHtml(d, res.qc);
    }).catch(function () { /* handled by apiRequest */ });
  }

  function qcPost(did, path, body, okMsg) {
    return apiRequest("POST", "/api/deliverables/" + did + "/qc/" + path, body || {}).then(function (res) {
      if (res.qc) setQc(did, res.qc);
      toast(okMsg);
      loadSnapshot();
      return res;
    });
  }

  function onQcAction(did, action) {
    if (action === "submit") {
      qcPost(did, "submit", {}, "Signed and submitted for QC").catch(function (e) { toast(e.message); });
    } else if (action === "start") {
      qcPost(did, "start", {}, "QC started").catch(function (e) { toast(e.message); });
    } else if (action === "approve") {
      qcPost(did, "approve", {}, "Approved: both signatures recorded").catch(function (e) { toast(e.message); refreshQcPanel(did); });
    } else if (action === "reject") {
      promptModal("Reject QC", [{ id: "comment", label: "Comment for the programmer", type: "textarea", required: true }], "Reject",
        function (v) { return qcPost(did, "reject", { comment: v.comment }, "Rejected: returned to the programmer"); });
    } else if (action === "finding") {
      promptModal("Raise QC finding", [
        { id: "severity", label: "Severity", type: "select", options: ["minor", "major", "critical"], value: "major" },
        { id: "description", label: "Description", type: "textarea", required: true }
      ], "Raise finding", function (v) { return qcPost(did, "findings", v, "Finding raised"); });
    }
  }

  function onQcCheck(did, key, result) {
    var send = function (comment) {
      return qcPost(did, "check", { item_key: key, result: result, comment: comment || "" }, "Checklist: " + key + " \u2192 " + result);
    };
    if (result === "fail") {
      promptModal("Checklist item failed", [{ id: "comment", label: "What is wrong?", type: "textarea", required: true }], "Record",
        function (v) { return send(v.comment); });
    } else {
      send("").catch(function (e) { toast(e.message); });
    }
  }

  function onFindingAction(did, fid, action) {
    var post = function (body, msg) {
      return apiRequest("POST", "/api/qc/findings/" + fid + "/" + action, body).then(function (res) {
        if (res.qc) setQc(did, res.qc);
        toast(msg);
        loadSnapshot();
      });
    };
    if (action === "resolve") {
      promptModal("Resolve finding #" + fid, [{ id: "resolution", label: "How was it fixed?", type: "textarea", required: true }], "Resolve",
        function (v) { return post({ resolution: v.resolution }, "Finding resolved"); });
    } else if (action === "reopen") {
      promptModal("Reopen finding #" + fid, [{ id: "comment", label: "Why is it not fixed?", type: "textarea", required: true }], "Reopen",
        function (v) { return post({ comment: v.comment }, "Finding reopened"); });
    } else {
      post({}, "Finding verified and closed").catch(function (e) { toast(e.message); });
    }
  }

  /* Generic form dialog: fields [{id, label, type: text|textarea|select, options, value, required}] */
  function promptModal(title, fields, submitLabel, onSubmit) {
    var body = fields.map(function (f) {
      var input;
      if (f.type === "textarea") input = '<textarea id="pf-' + f.id + '" rows="3">' + esc(f.value || "") + "</textarea>";
      else if (f.type === "select") input = '<select class="zl-select" id="pf-' + f.id + '">' + f.options.map(function (o) {
        return '<option value="' + esc(o) + '"' + (o === f.value ? " selected" : "") + ">" + esc(o) + "</option>";
      }).join("") + "</select>";
      else input = '<input class="zl-input" id="pf-' + f.id + '" value="' + esc(f.value || "") + '">';
      return '<label class="pt-field">' + esc(f.label) + input + "</label>";
    }).join("") + '<div class="zt-msg" id="pt-form-msg" role="alert"></div>';
    openModal(title, body,
      '<button type="button" class="zl-btn" id="pf-cancel">Cancel</button><button type="button" class="zl-btn zl-btn-primary" id="pf-ok">' + esc(submitLabel) + "</button>",
      function () {
        $("#pf-cancel").onclick = closeModal;
        $("#pf-ok").onclick = function () {
          var values = {};
          for (var i = 0; i < fields.length; i++) {
            var v = $("#pf-" + fields[i].id).value.trim();
            if (fields[i].required && !v) { formMsg(fields[i].label + " is required.", true); return; }
            values[fields[i].id] = v;
          }
          Promise.resolve(onSubmit(values)).then(closeModal).catch(function (e) { formMsg(e.message, true); });
        };
      });
  }

  /* ======================================================================================
   * Protocols view: versions, v1-vs-v2 diff viewer, flags, import
   * ====================================================================================== */
  function protoStudyId() {
    if (S.studyId) return Number(S.studyId);
    var pv = (S.snapshot && S.snapshot.protocol_versions) || {};
    var ids = Object.keys(pv).filter(function (k) { return (pv[k] || []).length; });
    return ids.length ? Number(ids[0]) : null;
  }

  function studyVersions(sid, type) {
    var list = (((S.snapshot && S.snapshot.protocol_versions) || {})[String(sid)]) || [];
    return type ? list.filter(function (v) { return v.document_type === type; }) : list;
  }

  function renderProtocolsView() {
    if (!S.snapshot || !$("#pt-view-protocols")) return;
    var sid = protoStudyId();
    var st = sid !== null ? studyById(sid) : null;
    var note = $("#pt-proto-study-note");
    if (note) note.textContent = st ? st.study_code + " \u2014 " + st.title + (S.studyId ? "" : " (choose a study in the header to switch)") : "No protocol versions imported yet.";
    renderVersions(sid);
    renderFlagsPanel();
    renderSyntheticCard();
    populateDiffSelects(sid);
    if (S.view === "protocols") runDiff(false);
  }

  function renderVersions(sid) {
    var box = $("#pt-versions");
    if (!box) return;
    var list = sid !== null ? studyVersions(sid) : [];
    if (!list.length) {
      box.innerHTML = '<h3>Stored versions</h3><p class="zt-muted">Import a Protocol or SAP (.md or .docx) to start version tracking.</p>';
      return;
    }
    box.innerHTML = '<h3>Stored versions</h3><ol class="pt-version-list">' + list.slice().reverse().map(function (v) {
      return '<li class="pt-version" data-version-id="' + esc(v.id) + '" data-version-type="' + esc(v.document_type) + '">' +
        '<span class="pt-version-tag pt-doc-' + esc(v.document_type) + '">' + esc(v.document_type === "sap" ? "SAP" : "Protocol") + " " + esc(v.label || "?") + "</span>" +
        '<span class="pt-version-meta"><b>#' + esc(v.id) + "</b> " + esc(v.source_name) + '<br><span class="zt-muted">' + esc(v.document_date || "") +
        " \u00b7 imported " + esc(fmtTime(v.imported_at)) + " by " + esc(v.imported_by) + "</span></span></li>";
    }).join("") + "</ol>";
  }

  function renderFlagsPanel() {
    var box = $("#pt-flags-panel");
    if (!box) return;
    var flags = studyFlags();
    var counts = {};
    flags.forEach(function (f) { counts[f.flag_type] = (counts[f.flag_type] || 0) + 1; });
    box.innerHTML = '<h3>Open impact flags <span class="zt-muted">(' + flags.length + ")</span></h3>" +
      (flags.length
        ? '<div class="pt-flag-counts">' + Object.keys(counts).sort().map(function (k) { return pill(k + " " + counts[k], FLAG_COLOR[k]); }).join(" ") + "</div>" +
          '<ul class="pt-flag-list">' + flags.map(function (f) { return flagRowHtml(f, true); }).join("") + "</ul>"
        : '<p class="zt-muted">No open flags. Importing a new protocol/SAP version flags the deliverables it affects.</p>');
  }

  function populateDiffSelects(sid) {
    var typeSel = $("#pt-diff-type");
    var fromSel = $("#pt-diff-from");
    var toSel = $("#pt-diff-to");
    if (!typeSel || !fromSel || !toSel) return;
    typeSel.value = S.proto.type;
    var list = sid !== null ? studyVersions(sid, S.proto.type) : [];
    if (isStatic()) {
      var stored = ((S.snapshot.protocol_diffs || {})[String(sid)] || {})[S.proto.type];
      list = stored ? [stored.from_version, stored.to_version] : [];
    }
    var opt = function (v) { return '<option value="' + esc(v.id) + '">#' + esc(v.id) + " \u00b7 " + esc(v.label || "?") + " \u00b7 " + esc(v.source_name) + "</option>"; };
    fromSel.innerHTML = list.map(opt).join("");
    toSel.innerHTML = list.map(opt).join("");
    var ids = list.map(function (v) { return String(v.id); });
    // Unless the user pinned a pair, always show latest vs previous (new imports appear immediately).
    if (!S.proto.pinned || ids.indexOf(S.proto.to) < 0) S.proto.to = ids.length ? ids[ids.length - 1] : "";
    if (!S.proto.pinned || ids.indexOf(S.proto.from) < 0 || S.proto.from === S.proto.to) {
      var pos = ids.indexOf(S.proto.to);
      S.proto.from = pos > 0 ? ids[pos - 1] : (ids.length > 1 ? ids[ids.length - 1 === pos ? 0 : ids.length - 1] : "");
      if (S.proto.from === S.proto.to) S.proto.from = "";
    }
    fromSel.value = S.proto.from;
    toSel.value = S.proto.to;
    fromSel.disabled = toSel.disabled = isStatic() || list.length < 2;
    $("#pt-diff-run").disabled = list.length < 2;
  }

  function runDiff(force) {
    var view = $("#pt-diff-view");
    if (!view) return;
    var sid = protoStudyId();
    if (sid === null || !S.proto.from || !S.proto.to || S.proto.from === S.proto.to) {
      S.proto.diff = null;
      view.innerHTML = '<p class="zt-muted pt-diff-empty">At least two stored ' + (S.proto.type === "sap" ? "SAP" : "protocol") +
        " versions are needed to compare. Import a newer version to see a v1-vs-v2 diff and its impact.</p>";
      return;
    }
    var key = [sid, S.proto.type, S.proto.from, S.proto.to, S.snapshot.revision].join("|");
    if (!force && key === S.proto.diffKey && S.proto.diff) { renderDiff(S.proto.diff); return; }
    if (isStatic()) {
      var stored = ((S.snapshot.protocol_diffs || {})[String(sid)] || {})[S.proto.type];
      S.proto.diffKey = key;
      S.proto.diff = stored || null;
      if (stored) renderDiff(stored); else view.innerHTML = '<p class="zt-muted">No stored diff in this snapshot.</p>';
      return;
    }
    view.innerHTML = '<p class="zt-muted">Comparing\u2026</p>';
    apiRequest("GET", "/api/studies/" + sid + "/protocol-diff?type=" + encodeURIComponent(S.proto.type) +
      "&from=" + encodeURIComponent(S.proto.from) + "&to=" + encodeURIComponent(S.proto.to))
      .then(function (res) { S.proto.diffKey = key; S.proto.diff = res; renderDiff(res); })
      .catch(function (err) { view.innerHTML = '<p class="zt-bad">' + esc(err.message) + "</p>"; });
  }

  function fmtTime(iso) {
    var m = /^(\d{4}-\d{2}-\d{2})T(\d{2}:\d{2})/.exec(String(iso || ""));
    return m ? m[1] + " " + m[2] + " UTC" : String(iso || "");
  }

  function fmtValue(v) {
    if (v === null || v === undefined || v === "") return "(none)";
    if (Array.isArray(v)) return v.join(", ") || "(none)";
    return String(v);
  }

  function renderDiff(res) {
    var view = $("#pt-diff-view");
    if (!view) return;
    var diff = res.diff;
    var sym = { added: "+", removed: "\u2212", modified: "~" };
    var sections = ["metadata", "arms", "endpoints", "milestones", "populations", "datasets", "shells"];
    var titles = { metadata: "Study metadata", arms: "Treatment arms", endpoints: "Endpoints", milestones: "Milestones",
      populations: "Analysis populations", datasets: "Datasets", shells: "TLG outputs" };
    var html = '<div class="pt-diff-head"><h3>' + esc(diff.label) + "</h3>" +
      '<span class="zt-muted">#' + esc(res.from_version.id) + " " + esc(res.from_version.source_name) + " \u2192 #" + esc(res.to_version.id) + " " + esc(res.to_version.source_name) + "</span></div>";
    if (diff.is_empty) html += '<p class="zt-muted">No structural changes between these versions.</p>';
    html += (diff.warnings || []).map(function (w) { return '<div class="pt-issue pt-issue-warning">' + esc(w) + "</div>"; }).join("");
    sections.forEach(function (sec) {
      var items = diff.changes.filter(function (c) { return c.section === sec; });
      if (!items.length) return;
      html += '<section class="pt-diff-section" data-section="' + sec + '"><h4>' + esc(titles[sec]) + ' <span class="zt-muted">(' + items.length + ")</span></h4>";
      html += items.map(function (c) {
        if (sec === "metadata" && c.fields.length === 1) {
          var mf = c.fields[0];
          var long = typeof mf.old === "string" && typeof mf.new === "string" && Math.max(mf.old.length, mf.new.length) > 90;
          var delta = long ? esc(c.description.slice(c.key.length + 1))
            : "<del>" + esc(fmtValue(mf.old)) + "</del> \u2192 <ins>" + esc(fmtValue(mf.new)) + "</ins>";
          return '<div class="pt-chg pt-chg-' + esc(c.change) + '" data-change-key="' + esc(c.key) + '">' +
            '<span class="pt-chg-sym" aria-label="' + esc(c.change) + '">' + sym[c.change] + "</span>" +
            '<div class="pt-chg-main"><b>' + esc(c.key.replace(/_/g, " ")) + '</b> <span class="pt-chg-inline">' + delta + "</span></div></div>";
        }
        var fields = c.change === "modified" ? '<ul class="pt-chg-fields">' + c.fields.map(function (fc) {
          var long = typeof fc.old === "string" && typeof fc.new === "string" && Math.max(fc.old.length, fc.new.length) > 90;
          if (long) return "<li><code>" + esc(fc.field) + "</code> " + esc(c.description.split(fc.field + " ").pop()) + "</li>";
          return "<li><code>" + esc(fc.field) + '</code> <del>' + esc(fmtValue(fc.old)) + "</del> \u2192 <ins>" + esc(fmtValue(fc.new)) + "</ins></li>";
        }).join("") + "</ul>" : "";
        return '<div class="pt-chg pt-chg-' + esc(c.change) + '" data-change-key="' + esc(c.key) + '">' +
          '<span class="pt-chg-sym" aria-label="' + esc(c.change) + '">' + sym[c.change] + "</span>" +
          '<div class="pt-chg-main"><b>' + esc(c.key) + "</b> " + (c.label && c.label !== c.key && sec !== "metadata" ? esc(c.label) : "") +
          (c.level !== "info" ? ' <span class="pt-lvl pt-lvl-' + esc(c.level) + '">' + esc(c.level) + "</span>" : "") +
          (c.note ? ' <span class="zt-muted">' + esc(c.note) + "</span>" : "") + fields + "</div></div>";
      }).join("") + "</section>";
    });
    var impacts = res.impacts || [];
    html += '<section class="pt-diff-section pt-impact"><h4>Impact on deliverables <span class="zt-muted">(' + impacts.length + ")</span></h4>";
    html += impacts.length
      ? '<table class="zt-table"><thead><tr><th>Output</th><th>Status</th><th>Impact</th><th>Flags</th><th>Reasons</th></tr></thead><tbody>' +
        impacts.map(function (im) {
          return '<tr data-impact="' + esc(im.code) + '"><td><button type="button" class="zt-link" data-open-deliv="' + esc(im.deliverable_id) + '">' + esc(im.code) + "</button></td>" +
            "<td>" + pill(im.status, STATUS_COLOR[im.status]) + '</td><td><span class="pt-lvl pt-lvl-' + esc(im.level) + '">' + esc(im.level) + "</span></td>" +
            "<td>" + (im.flags.length ? im.flags.map(function (f) { return pill(f, FLAG_COLOR[f]); }).join(" ") : '<span class="zt-muted">none (not started)</span>') + "</td>" +
            '<td><ul class="pt-flag-reasons">' + im.reasons.map(function (r) { return "<li>" + esc(r) + "</li>"; }).join("") + "</ul></td></tr>";
        }).join("") + "</tbody></table>"
      : '<p class="zt-muted">No tracked deliverable is affected.</p>';
    html += "</section>";
    view.innerHTML = html;
  }

  function readDocumentFile(file) {
    return new Promise(function (resolve, reject) {
      var reader = new FileReader();
      var isDocx = /\.docx$/i.test(file.name);
      reader.onerror = function () { reject(new Error("Could not read " + file.name)); };
      reader.onload = function () {
        if (!isDocx) { resolve({ filename: file.name, content: reader.result }); return; }
        var bytes = new Uint8Array(reader.result);
        var bin = "";
        for (var i = 0; i < bytes.length; i += 0x8000) bin += String.fromCharCode.apply(null, bytes.subarray(i, i + 0x8000));
        resolve({ filename: file.name, content_base64: btoa(bin) });
      };
      if (isDocx) reader.readAsArrayBuffer(file); else reader.readAsText(file);
    });
  }

  function importReportHtml(r) {
    var list = function (label, obj) {
      var parts = Object.keys(obj).filter(function (k) { return obj[k].length; }).map(function (k) {
        var names = obj[k].map(function (x) { return typeof x === "object" ? x.code : x; });
        return k + " " + names.length + (k === "unchanged" ? "" : " (" + names.join(", ") + ")");
      });
      return '<div class="pt-field"><b>' + label + "</b><span>" + esc(parts.join("; ") || "-") + "</span></div>";
    };
    var flags = {};
    (r.flags || []).forEach(function (f) { flags[f.flag_type] = (flags[f.flag_type] || 0) + 1; });
    return '<div class="pt-import-report" id="imp-report">' +
      '<div class="pt-field"><b>Document</b><span>' + esc(r.document.source_name + " \u00b7 " + r.document.document_type + " " + (r.document.document_version || "")) + "</span></div>" +
      '<div class="pt-field"><b>Study</b><span>' + esc(r.study.study_code + " (" + r.study.action + (r.study.changed_fields.length ? ": " + r.study.changed_fields.join(", ") : "") + ")") + "</span></div>" +
      list("Arms", r.arms) + list("Milestones", r.milestones) + list("Outputs", r.deliverables) + list("Specs", r.specs) +
      (r.not_in_document.length ? '<div class="pt-field"><b>No longer in document</b><span>' + esc(r.not_in_document.join(", ")) + " (kept, flagged for review)</span></div>" : "") +
      '<div class="pt-field"><b>Version</b><span>' + esc(r.version.recorded ? "new snapshot" + (r.version.previous_version_id ? " (diffed against #" + r.version.previous_version_id + ")" : " (baseline)") : "identical to stored snapshot #" + r.version.version_id) + "</span></div>" +
      (r.diff ? '<div class="pt-field"><b>Changes</b><span>' + esc(r.diff.label + ": " + r.diff.changes.length + " change(s)") + "</span></div>" : "") +
      '<div class="pt-field"><b>Impact flags</b><span>' + (Object.keys(flags).length ? Object.keys(flags).sort().map(function (k) { return pill(k + " " + flags[k], FLAG_COLOR[k]); }).join(" ") : "none") + "</span></div>" +
      (r.warnings || []).map(function (w) { return '<div class="pt-issue pt-issue-warning">' + esc(w) + "</div>"; }).join("") +
      "</div>";
  }

  function openProtocolImportModal() {
    if (isStatic()) { toast("Static snapshot is read-only."); return; }
    var body =
      '<p class="zt-muted">Protocol or Statistical Analysis Plan as Markdown (.md) or Word (.docx). Preview first: a dry run shows exactly what would change, including new impact flags.</p>' +
      '<label class="pt-field">Document<input type="file" id="imp-file" accept=".md,.markdown,.txt,.docx"></label>' +
      '<label class="pt-field">\u2026or a bundled synthetic example<select class="zl-select" id="imp-example">' +
        '<option value="">(choose an example)</option></select></label>' +
      '<div class="pt-field-row">' +
        '<label class="pt-field">Target study (optional)<input class="zl-input" id="imp-study-code" placeholder="document protocol number"></label>' +
        '<label class="zt-check" style="align-self:end"><input type="checkbox" id="imp-force"> Allow older version</label>' +
      "</div>" +
      '<div id="imp-result"></div><div class="zt-msg" id="pt-form-msg" role="alert"></div>';
    var previewed = null;
    var chosen = null;  // File from the picker or a fetched synthetic example
    openModal("Import Protocol / SAP", body,
      '<button type="button" class="zl-btn" id="imp-cancel2">Cancel</button>' +
      '<button type="button" class="zl-btn" id="imp-preview">Preview (dry run)</button>' +
      '<button type="button" class="zl-btn zl-btn-primary" id="imp-go" disabled>Import</button>',
      function () {
        $("#imp-cancel2").onclick = closeModal;
        var reset = function () { previewed = null; $("#imp-go").disabled = true; $("#imp-result").innerHTML = ""; formMsg(""); };
        $("#imp-file").onchange = function () { chosen = $("#imp-file").files[0] || null; $("#imp-example").value = ""; reset(); };
        loadSyntheticList().then(function (docs) {
          $("#imp-example").innerHTML = '<option value="">(choose an example)</option>' + docs.map(function (d) {
            return '<option value="' + esc(d.name) + '">' + esc(d.order + ". " + d.name) + "</option>";
          }).join("");
        }).catch(function () { /* examples are optional */ });
        $("#imp-example").onchange = function () {
          var name = $("#imp-example").value;
          reset();
          $("#imp-file").value = "";
          chosen = null;
          if (!name) return;
          apiBlob("/api/synthetic/" + encodeURIComponent(name)).then(function (blob) {
            chosen = new File([blob], name);
            formMsg("Loaded example " + name + ". Preview it next.");
          }).catch(function (e) { formMsg(e.message, true); });
        };
        var send = function (dryRun) {
          var file = chosen;
          if (!file) { formMsg("Choose a .md or .docx file first.", true); return Promise.resolve(null); }
          return readDocumentFile(file).then(function (docPayload) {
            docPayload.dry_run = dryRun;
            docPayload.force = $("#imp-force").checked;
            var code = $("#imp-study-code").value.trim();
            if (code) docPayload.study_code = code;
            return apiRequest("POST", "/api/protocols/import", docPayload);
          });
        };
        $("#imp-preview").onclick = function () {
          formMsg("");
          send(true).then(function (r) {
            if (!r) return;
            previewed = chosen;
            $("#imp-result").innerHTML = "<h4>Dry run \u2014 nothing saved yet</h4>" + importReportHtml(r);
            $("#imp-go").disabled = false;
          }).catch(function (e) { formMsg(e.message, true); });
        };
        $("#imp-go").onclick = function () {
          if (!previewed || previewed !== chosen) { formMsg("Preview this file before importing.", true); return; }
          send(false).then(function (r) {
            closeModal();
            S.proto.type = r.document.document_type === "sap" ? "sap" : "protocol";
            S.proto.from = S.proto.to = "";
            S.proto.pinned = false;
            toast("Imported " + r.document.source_name + " (" + r.flags.length + " flag change(s))");
            switchView("protocols");
            loadSnapshot();
          }).catch(function (e) { formMsg(e.message, true); });
        };
      });
  }

  function openDeliverable(did) {
    S.selectedDeliverableId = Number(did);
    switchView("tracker");
    renderDeliverablesTable();
    renderDeliverableDrawer();
  }

  /* ---- Studies & Milestones View ---- */
  function renderStudiesView() {
    var grid = $("#pt-studies-grid");
    if (!grid || !S.snapshot) return;
    var studies = S.snapshot.studies || [];
    if (!studies.length) {
      grid.innerHTML = '<div class="zt-card"><p class="zt-muted">No studies registered yet.</p></div>';
      return;
    }
    grid.innerHTML = studies.map(function (st) {
      var delCount = (S.snapshot.deliverables || []).filter(function (d) { return Number(d.study_id) === Number(st.id); }).length;
      var msHtml = (st.milestones || []).length
        ? '<ul class="pt-ms-list">' + st.milestones.map(function (m) {
            return '<li><span><b>' + esc(m.code) + "</b> " + esc(m.name) + '</span><span class="zt-muted">' + esc(m.target_date + " \u00b7 " + m.status) + "</span></li>";
          }).join("") + "</ul>"
        : '<p class="zt-muted" style="margin:0">No milestones yet.</p>';
      var armsHtml = (st.arms || []).map(function (a) {
        return '<span class="pt-tag">' + esc(a.short || a.label) + "</span>";
      }).join("");

      return (
        '<article class="pt-study-card">' +
          '<div class="pt-study-head">' +
            '<div><span class="pt-study-code">' + esc(st.study_code) + '</span> <span class="zt-chip">' + esc(st.protocol_version) + "</span></div>" +
            pill(st.status, st.status === "Completed" ? "mint" : "teal") +
          "</div>" +
          '<h3 style="margin:0;font-size:16px">' + esc(st.title) + "</h3>" +
          '<div class="zt-muted">' + esc([st.therapeutic_area, st.phase, st.indication].filter(Boolean).join(" \u00b7 ")) + "</div>" +
          '<p style="margin:0;font-size:12.5px;color:var(--zl-ink-2)">' + esc(st.summary || st.design || "") + "</p>" +
          '<div class="pt-tpl-meta">' + armsHtml + '<span class="pt-tag">N=' + esc(st.target_enrollment) + '</span><span class="pt-tag">' + delCount + " deliverables</span></div>" +
          '<div><div class="zt-muted" style="margin-bottom:6px;font-weight:600">Milestones</div>' + msHtml + "</div>" +
          '<div style="display:flex;gap:8px;justify-content:flex-end">' +
            '<button type="button" class="zl-btn zl-btn-sm" data-study-focus="' + esc(st.id) + '">Filter Tracker</button>' +
            (canLead() ? '<button type="button" class="zl-btn zl-btn-sm zl-btn-primary" data-study-populate="' + esc(st.id) + '">+ Populate Standard TLGs</button>' : "") +
          "</div>" +
        "</article>"
      );
    }).join("");
  }

  /* ---- Spec Traceability Matrix View ---- */
  function renderSpecsMatrix() {
    var wrap = $("#pt-specs-table-wrap");
    var sumEl = $("#pt-spec-summary");
    if (!wrap || !S.snapshot) return;
    var rows = filteredDeliverables();
    var specs = S.snapshot.specs || {};
    var vals = S.snapshot.validations || {};

    var validCount = rows.filter(function (d) {
      var v = vals[d.id] || vals[String(d.id)];
      return v && v.valid;
    }).length;
    if (sumEl) sumEl.textContent = validCount + " / " + rows.length + " deliverables have valid linked specifications";

    wrap.innerHTML =
      '<table class="zt-table"><thead><tr>' +
        "<th>Code</th><th>Title</th><th>Template</th><th>Shell Ref</th><th>Population</th><th>Datasets</th><th>ARD</th><th>Validation</th>" +
      "</tr></thead><tbody>" +
      rows.map(function (d) {
        var sp = specs[d.id] || specs[String(d.id)] || null;
        var val = vals[d.id] || vals[String(d.id)] || null;
        return (
          '<tr data-spec-row="' + esc(d.id) + '" style="cursor:pointer">' +
            '<td><span class="zt-out">' + esc(d.code) + "</span></td>" +
            "<td>" + esc(d.title) + "</td>" +
            '<td><span class="zt-out">' + esc(d.template_id || "-") + "</span></td>" +
            "<td><code>" + esc((sp && sp.shell_reference) || "-") + "</code></td>" +
            "<td>" + esc((sp && sp.population) || "(unlinked)") + "</td>" +
            "<td>" + (sp && sp.datasets ? sp.datasets.map(function (x) { return '<span class="pt-tag">' + esc(x) + "</span>"; }).join(" ") : "-") + "</td>" +
            "<td>" + (sp && sp.ard_enabled ? '<span class="pt-tag pt-tag-ard">ARD</span>' : "-") + "</td>" +
            "<td>" + scoreBadge(val) + "</td>" +
          "</tr>"
        );
      }).join("") +
      "</tbody></table>";
  }

  /* ---- Modal Helpers ---- */
  function openModal(title, bodyHtml, footHtml, onReady) {
    var back = $("#pt-modal-backdrop");
    $("#pt-modal-title").textContent = title;
    $("#pt-modal-body").innerHTML = bodyHtml;
    $("#pt-modal-foot").innerHTML = footHtml;
    back.hidden = false;
    if (typeof onReady === "function") onReady($("#pt-modal-body"), $("#pt-modal-foot"));
  }

  function closeModal() {
    var back = $("#pt-modal-backdrop");
    if (back) back.hidden = true;
  }

  function openNewDeliverableModal(prefillTemplateId) {
    if (isStatic()) { toast("Static snapshot is read-only."); return; }
    var studies = (S.snapshot && S.snapshot.studies) || [];
    if (!studies.length) { toast("Register a study first."); return; }
    var defaultStudy = S.studyId || String(studies[0].id);
    var tpl = prefillTemplateId && S.catalogCtrl ? S.catalogCtrl.getById(prefillTemplateId) : null;

    var studyOpts = studies.map(function (st) {
      return '<option value="' + esc(st.id) + '"' + (String(st.id) === String(defaultStudy) ? " selected" : "") + ">" +
        esc(st.study_code + " \u2014 " + st.title) + "</option>";
    }).join("");

    var body =
      '<label class="pt-field">Study<select class="zl-select" id="m-study">' + studyOpts + "</select></label>" +
      '<div class="pt-field-row">' +
        '<label class="pt-field">Deliverable Code<input class="zl-input" id="m-code" value="' + esc(tpl ? tpl.id.replace(/\s+/g, "_") : "T-14.1.1") + '" required></label>' +
        '<label class="pt-field">Catalog Template ID<input class="zl-input" id="m-tpl" value="' + esc(tpl ? tpl.id : "") + '"></label>' +
      "</div>" +
      '<label class="pt-field">Title<input class="zl-input" id="m-title" value="' + esc(tpl ? tpl.title : "") + '" required></label>' +
      '<div class="pt-field-row">' +
        (S.auth.multi
          ? '<label class="pt-field">Owner (programmer)<select class="zl-select" id="m-owner">' + userOptions("programmer", "") + "</select></label>"
          : '<label class="pt-field">Owner Placeholder<input class="zl-input" id="m-owner" value="prog-01@example.com"></label>') +
        '<label class="pt-field">Due Date<input class="zl-input" type="date" id="m-due"></label>' +
      "</div>" +
      '<label class="zt-mine"><input type="checkbox" id="m-autospec" checked> Auto-scaffold linked specification metadata</label>';

    openModal(
      tpl ? "Track Catalog Template: " + tpl.id : "New Deliverable",
      body,
      '<button type="button" class="zl-btn" id="m-cancel">Cancel</button>' +
      '<button type="button" class="zl-btn zl-btn-primary" id="m-save">Create Deliverable</button>',
      function () {
        $("#m-cancel").onclick = closeModal;
        $("#m-save").onclick = function () {
          var payload = {
            study_id: Number($("#m-study").value),
            code: $("#m-code").value.trim(),
            title: $("#m-title").value.trim(),
            template_id: $("#m-tpl").value.trim(),
            deliverable_type: tpl ? tpl.output_type : "Table",
            topic: tpl ? tpl.topic : "General",
            owner: $("#m-owner").value.trim(),
            due_date: $("#m-due").value || null,
            auto_spec: $("#m-autospec").checked
          };
          apiRequest("POST", "/api/deliverables", payload).then(function (res) {
            closeModal();
            S.selectedDeliverableId = res.deliverable.id;
            switchView("tracker");
            toast("Created deliverable " + res.deliverable.code);
            loadSnapshot();
          }).catch(function (err) { toast(err.message); });
        };
      }
    );
  }

  function openSpecEditorModal(deliverableId) {
    if (isStatic()) { toast("Static snapshot is read-only."); return; }
    var d = deliverableById(deliverableId);
    if (!d) return;
    var sp = (S.snapshot.specs || {})[d.id] || (S.snapshot.specs || {})[String(d.id)] || {};
    var body =
      '<div class="pt-field-row">' +
        '<label class="pt-field">Spec Version<input class="zl-input" id="sp-ver" value="' + esc(sp.spec_version || "1.0") + '"></label>' +
        '<label class="pt-field">Shell Reference<input class="zl-input" id="sp-shell" value="' + esc(sp.shell_reference || ("SAP-" + d.code)) + '"></label>' +
      "</div>" +
      '<label class="pt-field">Specification Title<input class="zl-input" id="sp-title" value="' + esc(sp.title || d.title) + '"></label>' +
      '<div class="pt-field-row">' +
        '<label class="pt-field">Population<input class="zl-input" id="sp-pop" value="' + esc(sp.population || "Safety Population") + '"></label>' +
        '<label class="pt-field">Population Filter<input class="zl-input" id="sp-flt" value="' + esc(sp.population_filter || 'SAFFL == "Y"') + '"></label>' +
      "</div>" +
      '<label class="pt-field">CDISC Datasets (comma-separated)<input class="zl-input" id="sp-ds" value="' + esc((sp.datasets || ["ADSL"]).join(", ")) + '"></label>' +
      '<label class="pt-field">Key Variables (comma-separated)<input class="zl-input" id="sp-vars" value="' + esc((sp.key_variables || ["USUBJID", "ACTARM", "SAFFL"]).join(", ")) + '"></label>' +
      '<label class="pt-field">Analysis Method<textarea id="sp-method" rows="2">' + esc(sp.analysis_method || "Descriptive summary by treatment arm") + "</textarea></label>" +
      '<label class="zt-mine"><input type="checkbox" id="sp-ard"' + (sp.ard_enabled ? " checked" : "") + "> ARD-enabled output</label>";

    openModal(
      "Specification Metadata \u2014 " + d.code,
      body,
      '<button type="button" class="zl-btn" id="sp-cancel">Cancel</button>' +
      '<button type="button" class="zl-btn zl-btn-primary" id="sp-save">Save &amp; Validate</button>',
      function () {
        $("#sp-cancel").onclick = closeModal;
        $("#sp-save").onclick = function () {
          apiRequest("PUT", "/api/deliverables/" + d.id + "/spec", {
            spec_version: $("#sp-ver").value.trim(),
            shell_reference: $("#sp-shell").value.trim(),
            title: $("#sp-title").value.trim(),
            population: $("#sp-pop").value.trim(),
            population_filter: $("#sp-flt").value.trim(),
            datasets: $("#sp-ds").value,
            key_variables: $("#sp-vars").value,
            analysis_method: $("#sp-method").value.trim(),
            ard_enabled: $("#sp-ard").checked
          }).then(function (res) {
            closeModal();
            toast("Spec saved (score " + res.validation.score + "%)");
            loadSnapshot();
          }).catch(function (err) { toast(err.message); });
        };
      }
    );
  }

  function openNewStudyModal() {
    if (isStatic()) { toast("Static snapshot is read-only."); return; }
    var profiles = (S.snapshot && S.snapshot.profiles) || [];
    var profOpts = '<option value="">Custom study...</option>' + profiles.map(function (p) {
      return '<option value="' + esc(p.profile_key) + '">' + esc(p.title + " (" + p.therapeutic_area + " \u00b7 " + p.study_code + ")") + "</option>";
    }).join("");

    var body =
      '<label class="pt-field">Start from Synthetic Study Profile<select class="zl-select" id="st-prof">' + profOpts + "</select></label>" +
      '<div class="pt-field-row">' +
        '<label class="pt-field">Study Code<input class="zl-input" id="st-code" placeholder="ACME-ONC-401"></label>' +
        '<label class="pt-field">Protocol Version<input class="zl-input" id="st-ver" value="v1.0"></label>' +
      "</div>" +
      '<label class="pt-field">Study Title<input class="zl-input" id="st-title" placeholder="Study title"></label>' +
      '<div class="pt-field-row">' +
        '<label class="pt-field">Therapeutic Area<input class="zl-input" id="st-area" value="Oncology"></label>' +
        '<label class="pt-field">Phase<input class="zl-input" id="st-phase" value="Phase 3"></label>' +
      "</div>";

    openModal(
      "Register Clinical Study",
      body,
      '<button type="button" class="zl-btn" id="st-cancel">Cancel</button>' +
      '<button type="button" class="zl-btn zl-btn-primary" id="st-save">Register Study</button>',
      function () {
        $("#st-cancel").onclick = closeModal;
        $("#st-save").onclick = function () {
          var prof = $("#st-prof").value;
          var bodyObj = prof
            ? { profile_key: prof, study_code: $("#st-code").value.trim() || undefined, protocol_version: $("#st-ver").value.trim() }
            : {
                study_code: $("#st-code").value.trim(),
                title: $("#st-title").value.trim(),
                protocol_version: $("#st-ver").value.trim(),
                therapeutic_area: $("#st-area").value.trim(),
                phase: $("#st-phase").value.trim()
              };
          apiRequest("POST", "/api/studies", bodyObj).then(function (res) {
            closeModal();
            toast("Registered study " + res.study.study_code);
            loadSnapshot();
          }).catch(function (err) { toast(err.message); });
        };
      }
    );
  }

  function openImportCsvModal() {
    if (isStatic()) { toast("Static snapshot is read-only."); return; }
    var studies = (S.snapshot && S.snapshot.studies) || [];
    if (!studies.length) { toast("Register a study first."); return; }
    var studyOpts = studies.map(function (st) {
      return '<option value="' + esc(st.id) + '">' + esc(st.study_code + " \u2014 " + st.title) + "</option>";
    }).join("");
    var sample = "Code,Title,Type,Template,Owner,Priority,Due\nT-14.3.9,Custom Safety Table,Table,AET02,prog-01@example.com,High,2026-08-01";
    var body =
      '<label class="pt-field">Target Study<select class="zl-select" id="imp-study">' + studyOpts + "</select></label>" +
      '<label class="pt-field">Paste CSV or TSV (header row required)<textarea class="zt-paste" id="imp-text" rows="7">' + esc(sample) + "</textarea></label>";

    openModal(
      "Import Deliverables from CSV / TSV",
      body,
      '<button type="button" class="zl-btn" id="imp-cancel">Cancel</button>' +
      '<button type="button" class="zl-btn zl-btn-primary" id="imp-run">Import Rows</button>',
      function () {
        $("#imp-cancel").onclick = closeModal;
        $("#imp-run").onclick = function () {
          apiRequest("POST", "/api/deliverables/import", {
            study_id: Number($("#imp-study").value),
            csv: $("#imp-text").value
          }).then(function (res) {
            closeModal();
            toast("Imported: " + res.created + " added, " + res.updated + " updated");
            loadSnapshot();
          }).catch(function (err) { toast(err.message); });
        };
      }
    );
  }

  function downloadBlob(content, filename, mime) {
    var blob = new Blob([content], { type: mime });
    var url = URL.createObjectURL(blob);
    var a = doc.createElement("a");
    a.href = url;
    a.download = filename;
    doc.body.appendChild(a);
    a.click();
    doc.body.removeChild(a);
    setTimeout(function () { URL.revokeObjectURL(url); }, 1000);
  }

  function exportCurrentCsv() {
    var rows = filteredDeliverables();
    var head = ["ID", "Code", "Title", "Type", "Template", "Topic", "Status", "Priority", "Risk", "Milestone", "Due Date", "Owner", "QC Owner"];
    function q(v) { return '"' + String(v === null || v === undefined ? "" : v).replace(/"/g, '""') + '"'; }
    var lines = [head.map(q).join(",")].concat(rows.map(function (d) {
      return [d.id, d.code, d.title, d.deliverable_type, d.template_id, d.topic, d.status, d.priority, d.risk, d.milestone_code, d.due_date || "", d.owner, d.qc_owner].map(q).join(",");
    }));
    downloadBlob(lines.join("\n") + "\n", "protocol-deliverables.csv", "text/csv;charset=utf-8");
  }

  /* ---- Navigation & Events ---- */
  function switchView(viewName) {
    S.view = viewName;
    $$(".pt-nav-btn").forEach(function (btn) {
      btn.setAttribute("aria-selected", btn.getAttribute("data-view") === viewName ? "true" : "false");
    });
    $$(".pt-view").forEach(function (sec) {
      sec.hidden = sec.getAttribute("data-panel") !== viewName;
    });
    if (viewName === "dashboard" && S.dashboardCtrl) {
      S.dashboardCtrl.render(recomputeLocalDashboard());
    }
    if (viewName === "protocols") renderProtocolsView();
  }

  function toggleTheme() {
    var root = doc.documentElement;
    var next = root.getAttribute("data-zl-theme") === "dark" ? "light" : "dark";
    root.setAttribute("data-zl-theme", next);
    var btn = $("#pt-theme-btn");
    if (btn) btn.textContent = next === "dark" ? "Light mode" : "Dark mode";
    try { localStorage.setItem("zeal:theme", next); } catch (e) { /* offline storage optional */ }
  }

  function initTheme() {
    var saved = null;
    try { saved = localStorage.getItem("zeal:theme"); } catch (e) { saved = null; }
    if (saved === "dark" || saved === "light") {
      doc.documentElement.setAttribute("data-zl-theme", saved);
      var btn = $("#pt-theme-btn");
      if (btn) btn.textContent = saved === "dark" ? "Light mode" : "Dark mode";
    }
  }

  function bindGlobalEvents() {
    $$(".pt-nav-btn").forEach(function (btn) {
      btn.addEventListener("click", function () { switchView(btn.getAttribute("data-view")); });
    });

    $("#pt-theme-btn").addEventListener("click", toggleTheme);
    $("#pt-modal-close").addEventListener("click", closeModal);
    $("#pt-modal-backdrop").addEventListener("click", function (ev) {
      if (ev.target.id === "pt-modal-backdrop") closeModal();
    });

    $("#pt-study-select").addEventListener("change", function (ev) {
      S.studyId = ev.target.value;
      S.selectedDeliverableId = null;
      if (isStatic()) renderAllViews(); else loadSnapshot();
    });

    $("#pt-deliv-search").addEventListener("input", function (ev) { S.filters.query = ev.target.value; renderDeliverablesTable(); });
    $("#pt-deliv-status").addEventListener("change", function (ev) { S.filters.status = ev.target.value; renderDeliverablesTable(); });
    $("#pt-deliv-type").addEventListener("change", function (ev) { S.filters.type = ev.target.value; renderDeliverablesTable(); });
    $("#pt-deliv-priority").addEventListener("change", function (ev) { S.filters.priority = ev.target.value; renderDeliverablesTable(); });

    $("#pt-btn-new-deliv").addEventListener("click", function () { openNewDeliverableModal(null); });
    $("#pt-btn-import-csv").addEventListener("click", openImportCsvModal);
    $("#pt-btn-export-csv").addEventListener("click", exportCurrentCsv);
    $("#pt-btn-export-json").addEventListener("click", function () {
      if (!S.snapshot) return;
      downloadBlob(JSON.stringify(S.snapshot, null, 2), "protocol-tracker-snapshot.json", "application/json;charset=utf-8");
    });
    $("#pt-btn-new-study").addEventListener("click", openNewStudyModal);

    $("#pt-deliv-grid").addEventListener("click", function (ev) {
      var th = ev.target.closest("th[data-sort]");
      if (th) {
        var k = th.getAttribute("data-sort");
        S.sort = { key: k, dir: S.sort.key === k ? -S.sort.dir : 1 };
        renderDeliverablesTable();
        return;
      }
      var tr = ev.target.closest("tr[data-deliv-id]");
      if (tr) {
        S.selectedDeliverableId = Number(tr.getAttribute("data-deliv-id"));
        renderDeliverablesTable();
        renderDeliverableDrawer();
      }
    });

    $("#pt-deliv-drawer").addEventListener("click", function (ev) {
      if (ev.target.id === "pt-close-drawer") {
        S.selectedDeliverableId = null;
        renderDeliverablesTable();
        renderDeliverableDrawer();
        return;
      }
      var trBtn = ev.target.closest("[data-transition]");
      if (trBtn && S.selectedDeliverableId) {
        var nextStatus = trBtn.getAttribute("data-transition");
        apiRequest("POST", "/api/deliverables/" + S.selectedDeliverableId + "/status", { status: nextStatus })
          .then(function () {
            toast("Status updated to " + nextStatus);
            loadSnapshot();
          })
          .catch(function (err) { toast(err.message); });
        return;
      }
      var spBtn = ev.target.closest("[data-spec-edit]");
      if (spBtn) {
        openSpecEditorModal(Number(spBtn.getAttribute("data-spec-edit")));
        return;
      }
      var did = S.selectedDeliverableId;
      var qa = ev.target.closest("[data-qc-action]");
      if (qa && did) { onQcAction(did, qa.getAttribute("data-qc-action")); return; }
      var qchk = ev.target.closest("[data-qc-check]");
      if (qchk && did) { onQcCheck(did, qchk.getAttribute("data-qc-check"), qchk.getAttribute("data-result")); return; }
      var fa = ev.target.closest("[data-finding]");
      if (fa && did) { onFindingAction(did, fa.getAttribute("data-finding-id"), fa.getAttribute("data-finding")); return; }
      var fr = ev.target.closest("[data-flag-resolve]");
      if (fr) { resolveFlagPrompt(fr.getAttribute("data-flag-resolve")); return; }
      if (ev.target.closest("[data-enable-multi]")) { openBootstrapModal(); return; }
      var asg = ev.target.closest("[data-assign-save]");
      if (asg && did) {
        apiRequest("PATCH", "/api/deliverables/" + did, { owner: $("#pt-assign-owner").value, qc_owner: $("#pt-assign-qc").value })
          .then(function () { toast("Assignment saved"); S.qc = {}; loadSnapshot(); })
          .catch(function (err) { toast(err.message); });
      }
    });

    $("#pt-actor").addEventListener("click", function (ev) {
      if (ev.target.closest("#pt-enable-multi")) { openBootstrapModal(); return; }
      if (ev.target.closest("#pt-signin-btn")) { openSignInModal(""); return; }
      if (ev.target.closest("#pt-actor-btn")) {
        if ($("#pt-actor-menu")) closeActorMenu(); else openActorMenu();
      }
    });
    doc.addEventListener("click", function (ev) {
      if (!ev.target.closest("#pt-actor-menu") && !ev.target.closest("#pt-actor-btn")) closeActorMenu();
    });
    doc.addEventListener("keydown", function (ev) { if (ev.key === "Escape") closeActorMenu(); });

    $("#pt-btn-import-protocol").addEventListener("click", openProtocolImportModal);
    $("#pt-diff-type").addEventListener("change", function (ev) {
      S.proto.type = ev.target.value;
      S.proto.from = S.proto.to = "";
      S.proto.pinned = false;
      populateDiffSelects(protoStudyId());
      runDiff(true);
    });
    $("#pt-diff-from").addEventListener("change", function (ev) { S.proto.from = ev.target.value; S.proto.pinned = true; runDiff(true); });
    $("#pt-diff-to").addEventListener("change", function (ev) { S.proto.to = ev.target.value; S.proto.pinned = true; runDiff(true); });
    $("#pt-diff-run").addEventListener("click", function () { runDiff(true); });
    $("#pt-versions").addEventListener("click", function (ev) {
      var li = ev.target.closest("[data-version-id]");
      if (!li || isStatic()) return;
      S.proto.type = li.getAttribute("data-version-type");
      S.proto.to = li.getAttribute("data-version-id");
      S.proto.from = "";
      var ids = studyVersions(protoStudyId(), S.proto.type).map(function (v) { return String(v.id); });
      var pos = ids.indexOf(S.proto.to);
      S.proto.from = pos > 0 ? ids[pos - 1] : "";
      S.proto.pinned = true;
      populateDiffSelects(protoStudyId());
      runDiff(true);
    });
    $("#pt-synthetic").addEventListener("click", function (ev) {
      var dl = ev.target.closest("[data-syn-download]");
      if (!dl) return;
      var name = dl.getAttribute("data-syn-download");
      apiBlob("/api/synthetic/" + encodeURIComponent(name)).then(function (blob) {
        var url = URL.createObjectURL(blob);
        var a = doc.createElement("a");
        a.href = url;
        a.download = name;
        doc.body.appendChild(a);
        a.click();
        doc.body.removeChild(a);
        setTimeout(function () { URL.revokeObjectURL(url); }, 1000);
      }).catch(function (e) { toast(e.message); });
    });
    ["#pt-flags-panel", "#pt-diff-view"].forEach(function (sel) {
      $(sel).addEventListener("click", function (ev) {
        var od = ev.target.closest("[data-open-deliv]");
        if (od) { openDeliverable(od.getAttribute("data-open-deliv")); return; }
        var fr = ev.target.closest("[data-flag-resolve]");
        if (fr) resolveFlagPrompt(fr.getAttribute("data-flag-resolve"));
      });
    });

    $("#pt-studies-grid").addEventListener("click", function (ev) {
      var foc = ev.target.closest("[data-study-focus]");
      if (foc) {
        S.studyId = foc.getAttribute("data-study-focus");
        $("#pt-study-select").value = S.studyId;
        switchView("tracker");
        if (isStatic()) renderAllViews(); else loadSnapshot();
        return;
      }
      var pop = ev.target.closest("[data-study-populate]");
      if (pop) {
        var sid = pop.getAttribute("data-study-populate");
        apiRequest("POST", "/api/studies/" + sid + "/populate", { auto_spec: true })
          .then(function (res) {
            toast("Added " + res.added + " recommended deliverables");
            loadSnapshot();
          })
          .catch(function (err) { toast(err.message); });
      }
    });

    $("#pt-specs-table-wrap").addEventListener("click", function (ev) {
      var tr = ev.target.closest("tr[data-spec-row]");
      if (tr) {
        S.selectedDeliverableId = Number(tr.getAttribute("data-spec-row"));
        switchView("tracker");
        renderDeliverablesTable();
        renderDeliverableDrawer();
      }
    });
  }

  function applyTheme(theme) {
    if (theme !== "dark" && theme !== "light") return;
    doc.documentElement.setAttribute("data-zl-theme", theme);
    var btn = $("#pt-theme-btn");
    if (btn) btn.textContent = theme === "dark" ? "Light mode" : "Dark mode";
  }

  function boot() {
    initTheme();
    if (global.__TRACKER_EMBED__ || /[?&]embed=1(&|$)/.test(global.location.search)) {
      doc.body.classList.add("pt-embedded");  // the host (e.g. Zeal) provides brand, theme toggle and login
    }
    // Zeal and the tracker share the "zeal:theme" key: follow theme changes made by the host.
    global.addEventListener("storage", function (ev) { if (ev.key === "zeal:theme") applyTheme(ev.newValue); });
    S.catalogCtrl = global.ZealCatalog.create({
      onAddTemplate: function (tid) { openNewDeliverableModal(tid); },
      onInspectTemplate: function (tid) {
        var tpl = S.catalogCtrl.getById(tid);
        if (!tpl) return;
        var html =
          '<div class="pt-field"><b>Template ID</b><span class="pt-tpl-id">' + esc(tpl.id) + "</span></div>" +
          '<div class="pt-field"><b>Topic &amp; Catalog</b><span>' + esc(tpl.topic + " \u00b7 " + tpl.source_catalog) + "</span></div>" +
          '<div class="pt-field"><b>Population</b><span>' + esc(tpl.population || "-") + "</span></div>" +
          '<div class="pt-field"><b>Required Datasets</b><div class="pt-tpl-meta">' + (tpl.datasets || []).map(function (d) { return '<span class="pt-tag">' + esc(d) + "</span>"; }).join("") + "</div></div>" +
          '<div class="pt-field"><b>Default QC / Priority</b><span>' + esc(tpl.default_qc + " \u00b7 " + tpl.default_priority) + "</span></div>" +
          '<div class="pt-field"><b>Description</b><p style="margin:0">' + esc(tpl.description) + "</p></div>";
        openModal(
          tpl.title,
          html,
          '<button type="button" class="zl-btn" id="tpl-close">Close</button>' +
          (isStatic() ? "" : '<button type="button" class="zl-btn zl-btn-primary" id="tpl-track">+ Add to Tracker</button>'),
          function () {
            $("#tpl-close").onclick = closeModal;
            var trackBtn = $("#tpl-track");
            if (trackBtn) trackBtn.onclick = function () { closeModal(); openNewDeliverableModal(tpl.id); };
          }
        );
      }
    });
    S.dashboardCtrl = global.ZealDashboard.create({
      onOpenDeliverable: function (did) {
        S.selectedDeliverableId = did;
        switchView("tracker");
        renderDeliverablesTable();
        renderDeliverableDrawer();
      }
    });

    bindGlobalEvents();
    loadSessions();
    initAuth().then(function (ready) { if (ready) loadSnapshot(); });
  }

  function initAuth() {
    if (global.__TRACKER_MODE__ === "static" && global.__TRACKER_DATA__) return Promise.resolve(true);
    return apiRequest("GET", "/api/auth/status").then(function (st) {
      S.auth.multi = !!st.multi_user;
      if (st.sso) {
        // Embedded in a host (e.g. Zeal) that already authenticated the user: no tracker sign-in.
        S.auth.sso = true;
        S.auth.sessions = st.user ? (function () { var o = {}; o[st.user.username] = { token: null, user: st.user }; return o; })() : {};
        S.auth.current = st.user ? st.user.username : "";
        renderActor();
        return true;
      }
      if (!S.auth.multi) { renderActor(); return true; }
      if (st.user && S.auth.current) {
        S.auth.sessions[S.auth.current].user = st.user;
        saveSessions();
        renderActor();
        return true;
      }
      if (S.auth.current) { delete S.auth.sessions[S.auth.current]; S.auth.current = ""; saveSessions(); }
      renderActor();
      openSignInModal("This tracker is in multi-user mode. Sign in to continue.");
      return false;
    }).catch(function (err) { toast("Unable to reach the tracker API: " + err.message); return false; });
  }

  global.ProtocolTracker = {
    boot: boot,
    loadSnapshot: loadSnapshot,
    switchView: switchView,
    openDeliverable: openDeliverable,
    state: S
  };

  if (doc.readyState === "loading") {
    doc.addEventListener("DOMContentLoaded", boot);
  } else {
    boot();
  }
})(window);
