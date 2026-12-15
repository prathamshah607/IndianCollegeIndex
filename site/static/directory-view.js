/* Directory entry page: /directory/view/?s=<state>&c=<AISHE code>. Reads that state's file and shows one row, as AISHE
   lists it. A website is made a link only if it is one clean address; otherwise it is shown as written. */
(function () {
  var p = new URLSearchParams(location.search), s = p.get("s") || "", code = p.get("c") || "", box = document.getElementById("entry");
  var KIND = { university: "University", college: "College", standalone: "Standalone institution" };

  function esc(t) { return String(t).replace(/[&<>"]/g, function (c) { return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]; }); }
  function missing() {
    box.innerHTML = "<h1>Not found</h1><p>We could not find that institution in the directory.</p>" +
      '<p><a href="/states/">Browse colleges by state</a></p>';
  }
  function site(w) {
    w = (w || "").trim();
    if (!w || /^[-–.\s]*$/.test(w)) return "Not listed";
    if (/^(https?:\/\/)?[a-z0-9]([a-z0-9-]*[a-z0-9])?(\.[a-z0-9]([a-z0-9-]*[a-z0-9])?)+(:\d+)?(\/[^\s,&]*)?$/i.test(w))
      return '<a href="' + esc(/^https?:/i.test(w) ? w : "http://" + w) + '" rel="noopener nofollow">' + esc(w) + "</a>";
    return esc(w) + ' <small class="muted">(as AISHE lists it)</small>';
  }
  function row(label, html) { return html ? "<dt>" + label + "</dt><dd>" + html + "</dd>" : ""; }

  /* Colleges affiliated to a university: its own state's rows that name it as parent, plus the few in other states
     (kept in the file's "elsewhere"). Searchable by name or district, 100 at a time. */
  function affiliated(doc, F, code) {
    var kids = doc.rows.filter(function (x) { return x[F.parent_aishe_code] === code; }).map(function (x) { return x.concat([s]); })
      .concat(doc.elsewhere[code] || []);
    var box2 = document.getElementById("kids"), NS = doc.fields.length + 1, shown = 0, hits = kids, PAGE = 100;
    if (!kids.length) return;
    kids.forEach(function (x) { x._t = plain(x[F.aishe_name] + " " + x[F.district]); });
    box2.innerHTML = "<h2>Affiliated colleges (" + kids.length.toLocaleString("en-IN") + ")</h2>" +
      "<p>Colleges the directory lists as affiliated to this university.</p>" +
      '<form class="dir-form" onsubmit="return false"><input id="kq" type="search" placeholder="College name or district" ' +
      'aria-label="Search the affiliated colleges" autocomplete="off"></form>' +
      '<p id="kstat" class="muted" aria-live="polite"></p><ul class="links cols" id="klist"></ul>' +
      '<p><button type="button" id="kmore" class="dir-more" hidden>Show more</button></p>';
    var kq = document.getElementById("kq"), klist = document.getElementById("klist"), kstat = document.getElementById("kstat"),
        kmore = document.getElementById("kmore");
    function item(x) {
      var nirf = x[F.nirf_slug], st = x[NS - 1];
      var href = nirf ? "/college/" + nirf + "/" : "/directory/view/?s=" + st + "&c=" + encodeURIComponent(x[F.aishe_code]);
      var bits = [x[F.district], x[F.management]]; if (x[F.year_established]) bits.push("est. " + x[F.year_established]);
      return '<li><a href="' + esc(href) + '"><b>' + esc(x[F.aishe_name]) + "</b>" +
        (nirf ? '<span class="dir-tag">NIRF data</span>' : "") + "<small>" + esc(bits.filter(Boolean).join(" · ")) + "</small></a></li>";
    }
    function more() {
      var end = Math.min(shown + PAGE, hits.length), h = "";
      for (var i = shown; i < end; i++) h += item(hits[i]);
      klist.insertAdjacentHTML("beforeend", h); shown = end; kmore.hidden = shown >= hits.length;
      kstat.textContent = hits.length ? "Showing " + shown.toLocaleString("en-IN") + " of " + hits.length.toLocaleString("en-IN") + "." : "No college matches.";
    }
    function run() {
      var words = plain(kq.value).split(" ").filter(Boolean);
      hits = kids.filter(function (x) { return words.every(function (w) { return x._t.indexOf(w) >= 0; }); });
      klist.innerHTML = ""; shown = 0; more();
    }
    kq.addEventListener("input", run); kmore.addEventListener("click", more); run();
  }
  function plain(t) { return String(t).toLowerCase().replace(/&/g, " and ").replace(/[^a-z0-9]+/g, " ").trim(); }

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
        row("State", '<a href="/state/' + esc(s) + '/?all=1">' + esc(doc.state) + "</a>") +
        row("Official website", site(r[F.website])) +
        row("Established", esc(r[F.year_established])) +
        row("Managed by", esc(r[F.management])) +
        row("Type", esc(r[F.type])) +
        row("Location", esc(r[F.location])) +
        row("Part of", parent) +
        row("AISHE code", esc(code)) +
      "</dl>" +
      (r[F.aishe_kind] === "university" ? '<div id="kids"></div>' : "") +
      '<p class="source">Source: the AISHE directory (Ministry of Education), shown as listed. We have not corrected or ' +
      'checked it, so names, districts and websites may contain mistakes. <a href="/state/' + esc(s) + '/?all=1">Back to ' +
      esc(doc.state) + "</a></p>";
    if (r[F.aishe_kind] === "university") affiliated(doc, F, code);
  }).catch(missing);
})();
