/* SPDX-License-Identifier: MIT
 * Zeal TLG Catalog Browser (adapted for Protocol & Deliverable Tracker v1).
 * Provides live offline search, multi-facet filtering (topic, output type,
 * source catalog, CDISC dataset, featured, ARD-ready), template detail preview,
 * and one-click instantiation into a study's deliverable tracker.
 */
(function (global) {
  "use strict";

  function esc(val) {
    return String(val === null || val === undefined ? "" : val).replace(/[&<>"']/g, function (ch) {
      return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[ch];
    });
  }

  function populateSelect(sel, items, allLabel) {
    if (!sel) return;
    var cur = sel.value;
    var html = '<option value="">' + esc(allLabel) + "</option>";
    (items || []).forEach(function (item) {
      var name = typeof item === "string" ? item : item.name;
      var suffix = typeof item === "object" && item.count !== undefined ? " (" + item.count + ")" : "";
      html += '<option value="' + esc(name) + '">' + esc(name + suffix) + "</option>";
    });
    sel.innerHTML = html;
    if (cur) sel.value = cur;
  }

  function filterTemplates(templates, filters) {
    var q = (filters.query || "").trim().toLowerCase();
    return (templates || []).filter(function (tpl) {
      if (filters.topic && tpl.topic !== filters.topic) return false;
      if (filters.outputType && tpl.output_type !== filters.outputType) return false;
      if (filters.source && tpl.source_catalog !== filters.source) return false;
      if (filters.dataset) {
        var dsList = (tpl.datasets || []).map(function (d) { return String(d).toUpperCase(); });
        if (dsList.indexOf(filters.dataset.toUpperCase()) < 0) return false;
      }
      if (filters.featured && !tpl.featured) return false;
      if (filters.ard && !tpl.ard_ready) return false;
      if (!q) return true;
      var haystack = [
        tpl.id,
        tpl.title,
        tpl.topic,
        tpl.output_type,
        tpl.source_catalog,
        tpl.description,
        (tpl.datasets || []).join(" "),
        tpl.population
      ].join(" ").toLowerCase();
      return haystack.indexOf(q) >= 0;
    });
  }

  function renderCard(tpl) {
    var dsBadges = (tpl.datasets || []).map(function (ds) {
      return '<span class="pt-tag">' + esc(ds) + "</span>";
    }).join("");
    var flags = "";
    if (tpl.featured) flags += '<span class="pt-tag pt-tag-feat">Featured</span>';
    if (tpl.ard_ready) flags += '<span class="pt-tag pt-tag-ard">ARD</span>';

    return (
      '<article class="pt-tpl-card" data-template-id="' + esc(tpl.id) + '">' +
        '<div class="pt-tpl-top">' +
          '<span class="pt-tpl-id">' + esc(tpl.id) + "</span>" +
          '<span class="zt-chip">' + esc(tpl.output_type) + "</span>" +
          '<span class="zt-muted" style="margin-left:auto">' + esc(tpl.source_catalog) + "</span>" +
        "</div>" +
        '<div class="pt-tpl-title">' + esc(tpl.title) + "</div>" +
        '<p class="pt-tpl-desc">' + esc(tpl.description || tpl.topic) + "</p>" +
        '<div class="pt-tpl-meta">' + dsBadges + flags + "</div>" +
        '<div class="pt-tpl-foot">' +
          '<span class="zt-muted">' + esc(tpl.topic) + "</span>" +
          '<div style="display:flex;gap:6px">' +
            '<button type="button" class="zl-btn zl-btn-sm" data-cat-inspect="' + esc(tpl.id) + '">Spec</button>' +
            '<button type="button" class="zl-btn zl-btn-sm zl-btn-primary" data-cat-add="' + esc(tpl.id) + '">+ Track</button>' +
          "</div>" +
        "</div>" +
      "</article>"
    );
  }

  function createCatalogController(opts) {
    var state = {
      templates: [],
      facets: null,
      filters: {
        query: "",
        topic: "",
        outputType: "",
        source: "",
        dataset: "",
        featured: false,
        ard: false
      },
      bound: false
    };

    function getEls() {
      var doc = document;
      return {
        q: doc.getElementById("zl-catalog-q"),
        topic: doc.getElementById("pt-cat-topic"),
        type: doc.getElementById("pt-cat-type"),
        source: doc.getElementById("pt-cat-source"),
        dataset: doc.getElementById("pt-cat-dataset"),
        featured: doc.getElementById("pt-cat-featured"),
        ard: doc.getElementById("pt-cat-ard"),
        count: doc.getElementById("pt-cat-count"),
        grid: doc.getElementById("pt-catalog-grid")
      };
    }

    function render() {
      var els = getEls();
      if (!els.grid) return;
      var matched = filterTemplates(state.templates, state.filters);
      if (els.count) {
        els.count.textContent = matched.length + " of " + state.templates.length + " templates";
      }
      if (!matched.length) {
        els.grid.innerHTML =
          '<div class="zt-card" style="grid-column:1/-1;text-align:center">' +
          "<p class=\"zt-muted\">No catalog templates match your active filters.</p></div>";
        return;
      }
      els.grid.innerHTML = matched.map(renderCard).join("");
    }

    function bindEvents() {
      if (state.bound) return;
      var els = getEls();
      if (!els.grid) return;
      state.bound = true;

      if (els.q) {
        els.q.addEventListener("input", function () {
          state.filters.query = els.q.value;
          render();
        });
      }
      if (els.topic) {
        els.topic.addEventListener("change", function () {
          state.filters.topic = els.topic.value;
          render();
        });
      }
      if (els.type) {
        els.type.addEventListener("change", function () {
          state.filters.outputType = els.type.value;
          render();
        });
      }
      if (els.source) {
        els.source.addEventListener("change", function () {
          state.filters.source = els.source.value;
          render();
        });
      }
      if (els.dataset) {
        els.dataset.addEventListener("change", function () {
          state.filters.dataset = els.dataset.value;
          render();
        });
      }
      if (els.featured) {
        els.featured.addEventListener("change", function () {
          state.filters.featured = !!els.featured.checked;
          render();
        });
      }
      if (els.ard) {
        els.ard.addEventListener("change", function () {
          state.filters.ard = !!els.ard.checked;
          render();
        });
      }

      els.grid.addEventListener("click", function (ev) {
        var addBtn = ev.target.closest("[data-cat-add]");
        if (addBtn && opts && typeof opts.onAddTemplate === "function") {
          opts.onAddTemplate(addBtn.getAttribute("data-cat-add"));
          return;
        }
        var inspBtn = ev.target.closest("[data-cat-inspect]");
        if (inspBtn && opts && typeof opts.onInspectTemplate === "function") {
          opts.onInspectTemplate(inspBtn.getAttribute("data-cat-inspect"));
        }
      });
    }

    function setData(templates, facets) {
      state.templates = templates || [];
      state.facets = facets || null;
      var els = getEls();
      if (facets) {
        populateSelect(els.topic, facets.topics, "All topics");
        populateSelect(els.type, facets.output_types, "All output types");
        populateSelect(els.source, facets.source_catalogs, "All catalogs");
        populateSelect(els.dataset, facets.datasets, "All datasets");
      }
      bindEvents();
      render();
    }

    function getById(id) {
      return state.templates.filter(function (t) { return t.id === id; })[0] || null;
    }

    return {
      setData: setData,
      render: render,
      getById: getById,
      filterTemplates: filterTemplates
    };
  }

  global.ZealCatalog = {
    create: createCatalogController,
    filterTemplates: filterTemplates
  };
})(window);
