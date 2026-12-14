// Compare page: up to four colleges side by side. Reads small JSON files made by site/build_site.py.
// The page link holds the choice (?c=slug1,slug2&cat=Engineering), so it can be shared.
(function () {
  "use strict";
  var form = document.getElementById("pick"), out = document.getElementById("out"), list = document.getElementById("all");
  var bySlug = {}, byLabel = {};

  function money(v) {
    if (v >= 1e7) return "₹" + (v / 1e7).toFixed(2).replace(/\.?0+$/, "") + " crore";
    if (v >= 1e5) return "₹" + (v / 1e5).toFixed(2).replace(/\.?0+$/, "") + " lakh";
    return "₹" + Math.round(v).toLocaleString("en-IN");
  }
  function show(kind, v) {
    if (v === null || v === undefined) return "–";
    if (kind === "text") return esc(v);
    if (kind === "dec") return v.toFixed(2);
    if (kind === "money") return money(v);
    if (kind === "pct") return (v >= 10 || v === 0 ? v.toFixed(0) : v.toFixed(1)) + "%";
    if (kind === "ratio") return v.toFixed(1);
    if (kind === "grade") return v.toFixed(2);
    return Math.round(v).toLocaleString("en-IN");
  }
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
          return "<td>" + (m ? show(m[1], m[2]) + (m[3] ? "<br><small>" + esc(m[3]) + "</small>" : "") : "–") + "</td>";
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

  fetch("/data/colleges.json").then(function (r) { return r.json(); }).then(function (idx) {
    var opts = "";
    idx.forEach(function (c) {
      var label = c[0] + (c[1] ? ", " + c[1] : "");
      bySlug[c[4]] = label; byLabel[label.toLowerCase()] = c[4];
      opts += "<option value=\"" + esc(label) + "\">";
    });
    list.innerHTML = opts;
    var p = new URLSearchParams(location.search);
    var slugs = (p.get("c") || "").split(",").filter(function (s) { return bySlug[s]; }).slice(0, 4);
    slugs.forEach(function (s, i) { form.elements["c" + (i + 1)].value = bySlug[s]; });
    render(slugs, p.get("cat"));
  });

  form.addEventListener("submit", function (e) {
    e.preventDefault();
    var slugs = [];
    for (var i = 1; i <= 4; i++) {
      var s = byLabel[(form.elements["c" + i].value || "").trim().toLowerCase()];
      if (s && slugs.indexOf(s) < 0) slugs.push(s);
    }
    var sel = document.getElementById("cat");
    go(slugs, sel ? sel.value : null);
  });
})();
