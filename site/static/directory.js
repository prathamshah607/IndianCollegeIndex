/* Directory state page: loads one state's file, then shows districts, or the institutions matching the search
   and/or district. Nothing is shown until the person searches or picks a district, so a state's thousands of rows
   never land on a phone as one long list. */
(function () {
  var me = document.currentScript, file = me.dataset.file, stateSlug = me.dataset.state;
  var q = document.getElementById("q"), sel = document.getElementById("district"), status = document.getElementById("dir-status"),
      list = document.getElementById("dir-list"), more = document.getElementById("dir-more");
  var PAGE = 100, rows = [], F = {}, shown = 0, hits = [], parents = {};
  var KIND = { university: "University", college: "College", standalone: "Standalone institution" };

  function esc(s) { return String(s).replace(/[&<>"]/g, function (c) { return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]; }); }
  function plain(s) { return String(s).toLowerCase().replace(/&/g, " and ").replace(/[^a-z0-9]+/g, " ").trim(); }
  function num(n) { return n.toLocaleString("en-IN"); }

  function item(r) {
    var nirf = r[F.nirf_slug];
    var bits = [r[F.district], KIND[r[F.aishe_kind]] || "", r[F.management]];
    if (r[F.year_established]) bits.push("est. " + r[F.year_established]);
    var href = nirf ? "/college/" + nirf + "/" : "/directory/view/?s=" + stateSlug + "&c=" + encodeURIComponent(r[F.aishe_code]);
    return '<li><a href="' + href + '"><b>' + esc(r[F.aishe_name]) + "</b>" +
      (nirf ? '<span class="dir-tag">NIRF figures</span>' : "") +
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
      h += '<li><a href="?d=' + encodeURIComponent(d) + '" data-d="' + esc(d) + '"><b>' + esc(d) + "</b><small>" +
        num(counts[d]) + " institutions</small></a></li>";
    });
    list.innerHTML = h; more.hidden = true;
    status.textContent = "Pick a district, or type a name above.";
  }

  var counts = {};
  function run(push) {
    var words = plain(q.value).split(" ").filter(Boolean), d = sel.value;
    var p = new URLSearchParams();
    if (q.value.trim()) p.set("q", q.value.trim());
    if (d) p.set("d", d);
    if (push !== false) history.replaceState(null, "", p.toString() ? "?" + p : location.pathname);
    list.innerHTML = ""; shown = 0;
    if (!words.length && !d) return districtList();
    if (words.length && plain(q.value).length < 2) { status.textContent = "Type at least 2 letters."; more.hidden = true; return; }
    hits = rows.filter(function (r) {
      if (d && r[F.district] !== d) return false;
      return words.every(function (w) { return r._t.indexOf(w) >= 0; });
    });
    if (!hits.length) { status.textContent = "No institution matches. Try part of the name, or another district."; more.hidden = true; return; }
    showMore();
  }

  more.addEventListener("click", showMore);
  q.addEventListener("input", function () { run(); });
  sel.addEventListener("change", function () { run(); });
  list.addEventListener("click", function (e) {
    var a = e.target.closest("a[data-d]");
    if (!a) return;
    e.preventDefault(); sel.value = a.dataset.d; run(); window.scrollTo(0, 0);
  });

  fetch(file).then(function (r) { return r.json(); }).then(function (doc) {
    doc.fields.forEach(function (f, i) { F[f] = i; });
    parents = doc.parents; rows = doc.rows;
    rows.forEach(function (r) { r._t = plain(r[F.aishe_name] + " " + r[F.district]); counts[r[F.district]] = (counts[r[F.district]] || 0) + 1; });
    sel.insertAdjacentHTML("beforeend", Object.keys(counts).sort().map(function (d) {
      return '<option value="' + esc(d) + '">' + esc(d) + " (" + num(counts[d]) + ")</option>"; }).join(""));
    var p = new URLSearchParams(location.search);
    q.value = p.get("q") || ""; sel.value = counts[p.get("d")] ? p.get("d") : "";
    run(false);
  }).catch(function () { status.textContent = "Could not load the list. Check your connection and reload."; });
})();
