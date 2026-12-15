/* State page: the switch between the NIRF colleges (plain HTML, already on the page) and every institution in the AISHE
   directory. The directory list loads that state's file the first time it is shown, then shows districts, or the
   institutions matching the search and/or district. Nothing is listed until the person searches or picks a district,
   so a state's thousands of rows never land on a phone as one long list. */
(function () {
  var me = document.currentScript, file = me.dataset.file, stateSlug = me.dataset.state;
  var q = document.getElementById("q"), sel = document.getElementById("district"), status = document.getElementById("dir-status"),
      list = document.getElementById("dir-list"), more = document.getElementById("dir-more"),
      toggle = document.getElementById("dir-toggle"), nirfOnly = document.getElementById("nirf-only"),
      nirfView = document.getElementById("nirf-view"), allView = document.getElementById("all-view"),
      noteOn = document.getElementById("note-on"), noteOff = document.getElementById("note-off");
  var PAGE = 100, rows = [], entries = [], F = {}, shown = 0, hits = [], counts = {}, loaded = false;
  var NONE = "(district not listed)";
  var KIND = { university: "University", college: "College", standalone: "Standalone institution" };

  function esc(s) { return String(s).replace(/[&<>"]/g, function (c) { return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]; }); }
  function num(n) { return n.toLocaleString("en-IN"); }
  function dist(r) { return r[F.district] || NONE; }

  function item(r) {
    var nirf = r[F.nirf_slug];
    var bits = [r[F.district], KIND[r[F.aishe_kind]] || "", r[F.management]];
    if (r[F.year_established]) bits.push("est. " + r[F.year_established]);
    var href = nirf ? "/college/" + nirf + "/" : "/directory/view/?s=" + stateSlug + "&c=" + encodeURIComponent(r[F.aishe_code]);
    return '<li><a href="' + href + '"><b>' + esc(r[F.aishe_name]) + "</b>" +
      (nirf ? '<span class="dir-tag">NIRF data</span>' : "") +
      "<small>" + esc(bits.filter(Boolean).join(" · ")) + "</small></a></li>";
  }

  function showMore() {
    var end = Math.min(shown + PAGE, hits.length), h = "";
    for (var i = shown; i < end; i++) h += item(hits[i]);
    list.insertAdjacentHTML("beforeend", h);
    shown = end;
    more.hidden = shown >= hits.length;
    status.textContent = "Showing " + num(shown) + " of " + num(hits.length) + (hits.length === 1 ? " institution." : " institutions.");
  }

  function districtList() {
    var h = "";
    Object.keys(counts).sort().forEach(function (d) {
      h += '<li><a href="?all=1&d=' + encodeURIComponent(d) + '" data-d="' + esc(d) + '"><b>' + esc(d) + "</b><small>" +
        num(counts[d]) + " institutions</small></a></li>";
    });
    list.innerHTML = h; more.hidden = true;
    status.textContent = "Pick a district, or type a name above.";
  }

  function run(push) {
    var typed = q.value.trim(), d = sel.value;
    if (push !== false) setUrl(true);
    list.innerHTML = ""; shown = 0;
    if (!typed && !d) return districtList();
    if (typed && CollegeSearch.words(typed).join("").length < 2 && !d) { status.textContent = "Type at least 2 letters."; more.hidden = true; return; }
    if (typed) {
      hits = CollegeSearch.search(entries, typed, { filter: d ? function (e) { return dist(e.r) === d; } : null }).items
        .map(function (e) { return e.r; });
    } else hits = rows.filter(function (r) { return dist(r) === d; });
    if (!hits.length) { status.textContent = "No institution matches. Try part of the name, or another district."; more.hidden = true; return; }
    showMore();
  }

  function setUrl(all) {
    var p = new URLSearchParams();
    if (all) {
      p.set("all", "1");
      if (q.value.trim()) p.set("q", q.value.trim());
      if (sel.value) p.set("d", sel.value);
    }
    history.replaceState(null, "", p.toString() ? "?" + p : location.pathname);
  }

  function load() {
    if (loaded) return Promise.resolve();
    loaded = true;
    status.textContent = "Loading the list…";
    return fetch(file).then(function (r) { return r.json(); }).then(function (doc) {
      doc.fields.forEach(function (f, i) { F[f] = i; });
      rows = doc.rows;
      rows.forEach(function (r) {
        var e = CollegeSearch.prepare(r[F.aishe_name], r[F.district], r[F.nirf_slug] ? 1 : 0);
        e.r = r; entries.push(e);
        counts[dist(r)] = (counts[dist(r)] || 0) + 1;
      });
      sel.insertAdjacentHTML("beforeend", Object.keys(counts).sort().map(function (d) {
        return '<option value="' + esc(d) + '">' + esc(d) + " (" + num(counts[d]) + ")</option>"; }).join(""));
    }).catch(function () { loaded = false; status.textContent = "Could not load the list. Check your connection and reload."; throw 0; });
  }

  function view(all, first) {
    if (nirfView) nirfView.hidden = all;
    allView.hidden = !all;
    if (noteOn) { noteOn.hidden = all; noteOff.hidden = !all; }
    if (!all) { if (first !== true) setUrl(false); return; }
    load().then(function () {
      var p = new URLSearchParams(location.search);
      if (first === true) { q.value = p.get("q") || ""; sel.value = counts[p.get("d")] ? p.get("d") : ""; }
      run(first !== true);
    }, function () {});
  }

  more.addEventListener("click", showMore);
  q.addEventListener("input", function () { run(); });
  sel.addEventListener("change", function () { run(); });
  list.addEventListener("click", function (e) {
    var a = e.target.closest("a[data-d]");
    if (!a) return;
    e.preventDefault(); sel.value = a.dataset.d; run(); window.scrollTo(0, 0);
  });

  if (!toggle) return view(true, true);          // no NIRF data in this state: only the directory list
  toggle.hidden = false;                         // the switch needs script, so it only appears when script runs
  var p0 = new URLSearchParams(location.search), all0 = p0.get("all") === "1";
  nirfOnly.checked = !all0;
  nirfOnly.addEventListener("change", function () { view(!nirfOnly.checked); });
  if (all0) view(true, true);
})();
