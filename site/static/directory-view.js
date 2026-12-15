/* Directory entry page: /directory/view/?s=<state>&c=<AISHE code>. Reads that state's file and shows one row, as AISHE
   lists it. A website is made a link only if it is one clean address; otherwise it is shown as written. */
(function () {
  var p = new URLSearchParams(location.search), s = p.get("s") || "", code = p.get("c") || "", box = document.getElementById("entry");
  var KIND = { university: "University", college: "College", standalone: "Standalone institution" };

  function esc(t) { return String(t).replace(/[&<>"]/g, function (c) { return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]; }); }
  function missing() {
    box.innerHTML = "<h1>Not found</h1><p>We could not find that institution in the directory.</p>" +
      '<p><a href="/directory/">Search the Directory</a></p>';
  }
  function site(w) {
    w = (w || "").trim();
    if (!w || /^[-–.\s]*$/.test(w)) return "Not listed";
    if (/^(https?:\/\/)?[a-z0-9]([a-z0-9-]*[a-z0-9])?(\.[a-z0-9]([a-z0-9-]*[a-z0-9])?)+(:\d+)?(\/[^\s,&]*)?$/i.test(w))
      return '<a href="' + esc(/^https?:/i.test(w) ? w : "http://" + w) + '" rel="noopener nofollow">' + esc(w) + "</a>";
    return esc(w) + ' <small class="muted">(as AISHE lists it)</small>';
  }
  function row(label, html) { return html ? "<dt>" + label + "</dt><dd>" + html + "</dd>" : ""; }

  if (!/^[a-z0-9-]+$/.test(s) || !code) return missing();
  fetch("/data/directory/" + s + ".json").then(function (r) { if (!r.ok) throw 0; return r.json(); }).then(function (doc) {
    var F = {}; doc.fields.forEach(function (f, i) { F[f] = i; });
    var r = doc.rows.filter(function (x) { return x[F.aishe_code] === code; })[0];
    if (!r) return missing();
    var name = r[F.aishe_name], nirf = r[F.nirf_slug], pc = r[F.parent_aishe_code], pname = doc.parents[pc] || "", parent = "";
    if (pc && pname) {
      var pr = doc.rows.filter(function (x) { return x[F.aishe_code] === pc; })[0];
      parent = pr ? '<a href="' + (pr[F.nirf_slug] ? "/college/" + pr[F.nirf_slug] + "/" :
        "/directory/view/?s=" + s + "&c=" + encodeURIComponent(pc)) + '">' + esc(pname) + "</a>" : esc(pname);
    }
    document.title = name + " | Directory | " + document.title.split("|").pop().trim();
    box.innerHTML =
      "<h1>" + esc(name) + "</h1>" +
      "<p>" + esc(KIND[r[F.aishe_kind]] || "Institution") + " in " + esc(r[F.district]) + ", " + esc(doc.state) + ".</p>" +
      (nirf ? '<p><a class="dir-go" href="/college/' + esc(nirf) + '/">See its placements, salaries and other NIRF figures →</a></p>'
            : '<p class="note">We have no NIRF figures for this institution. It is listed in the government\'s AISHE directory, ' +
              "and this page shows what that directory says about it.</p>") +
      "<dl class=\"dir-facts\">" +
        row("District", esc(r[F.district])) +
        row("State", '<a href="/directory/' + esc(s) + '/">' + esc(doc.state) + "</a>") +
        row("Official website", site(r[F.website])) +
        row("Established", esc(r[F.year_established])) +
        row("Managed by", esc(r[F.management])) +
        row("Type", esc(r[F.type])) +
        row("Location", esc(r[F.location])) +
        row("Part of", parent) +
        row("AISHE code", esc(code)) +
      "</dl>" +
      '<p class="source">Source: the AISHE directory (Ministry of Education), shown as listed. We have not corrected or ' +
      'checked it, so names, districts and websites may contain mistakes. <a href="/directory/' + esc(s) + '/">Back to ' +
      esc(doc.state) + "</a></p>";
  }).catch(missing);
})();
