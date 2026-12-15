// Compare page: up to four colleges side by side. Loads each college's comparison data from the site.
// The page link holds the choice (?c=slug1,slug2&cat=Engineering), so it can be shared.
(function () {
  "use strict";
  var form = document.getElementById("pick"), out = document.getElementById("out");
  var bySlug = {}, byLabel = {};

  function esc(s) {
    return String(s).replace(/[&<>"]/g, function (c) { return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]; });
  }

  function render(slugs, cat) {
    if (!slugs.length) { out.innerHTML = ""; return; }
    out.innerHTML = "<p>Loading…</p>";
    Promise.all(slugs.map(function (s) {
      return fetch("/data/college/" + s + ".json").then(function (r) { return r.ok ? r.json() : null; });
    })).then(function (cs) {
      cs = cs.filter(Boolean);
      if (!cs.length) { out.innerHTML = "<p>Those colleges could not be found.</p>"; return; }
      // subjects every chosen college filed in; otherwise any subject at least one filed in
      var all = {}, common = Object.keys(cs[0].cats).filter(function (k) {
        return cs.every(function (c) { return c.cats[k]; });
      });
      cs.forEach(function (c) { Object.keys(c.cats).forEach(function (k) { all[k] = c.cats[k].name; }); });
      var cats = common.length ? common : Object.keys(all);
      if (cats.indexOf(cat) < 0) cat = cats[0];

      var h = "<p><label>Subject: <select id=\"cat\">" + cats.map(function (k) {
        return "<option value=\"" + esc(k) + "\"" + (k === cat ? " selected" : "") + ">" + esc(all[k]) + "</option>";
      }).join("") + "</select></label></p>";
      if (!common.length && cs.length > 1) h += "<p class=\"note\">These colleges did not file in a common subject. Some columns will be empty.</p>";

      var rows = {}, order = [];
      cs.forEach(function (c) {
        var f = c.cats[cat]; if (!f) return;
        Object.keys(f.metrics).forEach(function (k) {
          var m = f.metrics[k];
          if (m[2] === null) return;
          if (!rows[k]) { rows[k] = { label: m[0], kind: m[1] }; order.push(k); }
        });
      });
      // one line per figure name, then the colleges' values side by side: fits a phone with up to 4 colleges
      h += "<table class=\"cmp\"><thead><tr>" + cs.map(function (c) {
        var f = c.cats[cat];
        return "<th><a href=\"" + esc(c.url) + "\">" + esc(c.name) + "</a><br><small>" +
          (f ? "<a href=\"" + esc(f.url) + "\">NIRF " + f.year + " " + esc(f.name) + "</a>" : "no " + esc(all[cat]) + " filing") +
          "</small></th>";
      }).join("") + "</tr></thead><tbody>";
      order.forEach(function (k) {
        h += "<tr class=\"lbl\"><th colspan=\"" + cs.length + "\">" + esc(rows[k].label) + "</th></tr><tr>" + cs.map(function (c) {
          var m = c.cats[cat] && c.cats[cat].metrics[k];
          return "<td>" + (m ? esc(CollegeFormat.show(m[1], m[2])) + (m[3] ? "<br><small>" + esc(m[3]) + "</small>" : "") : "–") + "</td>";
        }).join("") + "</tr>";
      });
      h += "</tbody></table><p class=\"source\">Each college's most recent filing in this subject, as reported to NIRF. " +
        "Colleges may count things differently; open each college's page for the details and how each figure is worked out. " +
        "NIRF rank and scores are NIRF's own, and compare only within one subject and year.</p>";
      out.innerHTML = h;
      document.getElementById("cat").addEventListener("change", function () { go(slugs, this.value); });
    });
  }

  function go(slugs, cat) {
    var q = "?c=" + slugs.join(",") + (cat ? "&cat=" + encodeURIComponent(cat) : "");
    history.replaceState(null, "", q);
    render(slugs, cat);
  }

  var entries = [];
  /* what was typed in a box: an exact name from the list, or the one college it names ("nit trichy") */
  function resolve(input) {
    var text = (input.value || "").trim();
    if (input.dataset.slug && bySlug[input.dataset.slug] === text) return input.dataset.slug;
    if (byLabel[text.toLowerCase()]) return byLabel[text.toLowerCase()];
    var found = CollegeSearch.search(entries, text, { limit: 2 });
    return found.total === 1 ? found.items[0].slug : null;
  }

  for (var i = 1; i <= 4; i++) {
    (function (input, list) {
      CollegeFinder.attach(input, list, null, {
        filter: function (entry) { return !!entry.nirf; },
        select: function (entry) { input.value = bySlug[entry.nirf]; input.dataset.slug = entry.nirf; }
      });
    })(form.elements["c" + i], document.getElementById("compare-list-" + i));
  }

  CollegeSearch.loadAll().then(function (rows) {
    entries = rows.filter(function (entry) { return !!entry.nirf; });
    entries.forEach(function (entry) {
      var label = entry.name + (entry.district ? ", " + entry.district : "");
      entry.slug = entry.nirf;
      bySlug[entry.slug] = label; byLabel[label.toLowerCase()] = entry.slug;
    });
    var p = new URLSearchParams(location.search);
    var slugs = (p.get("c") || "").split(",").filter(function (s) { return bySlug[s]; }).slice(0, 4);
    slugs.forEach(function (s, i) { form.elements["c" + (i + 1)].value = bySlug[s]; });
    render(slugs, p.get("cat"));
  }).catch(function () { out.textContent = "Could not load the college list. Please try again."; });

  form.addEventListener("submit", function (e) {
    e.preventDefault();
    var slugs = [];
    for (var i = 1; i <= 4; i++) {
      var s = resolve(form.elements["c" + i]);
      if (s && slugs.indexOf(s) < 0) slugs.push(s);
    }
    var sel = document.getElementById("cat");
    go(slugs, sel ? sel.value : null);
  });
})();
