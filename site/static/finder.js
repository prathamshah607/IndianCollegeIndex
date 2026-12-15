/* The big search on the home page. Suggests colleges as you type, from every institution in India (data/search.json,
   loaded when the box is first used), through the same CollegeSearch every other box uses. Without script the form
   still works: it opens the A-Z list filtered by what was typed. */
(function () {
  var form = document.getElementById("finder"), input = document.getElementById("finder-q"),
      list = document.getElementById("finder-list"), status = document.getElementById("finder-status");
  var everyone = null, loading = false, shown = [], active = -1, timer, SHOW = 8;

  function esc(s) { return String(s).replace(/[&<>"]/g, function (c) { return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]; }); }
  function allUrl(q) { return "/colleges/?all=1&q=" + encodeURIComponent(q); }

  function close() {
    list.hidden = true; list.innerHTML = ""; shown = []; active = -1;
    input.setAttribute("aria-expanded", "false"); input.removeAttribute("aria-activedescendant");
  }
  function mark(i) {
    var rows = list.children;
    if (active >= 0 && rows[active]) rows[active].setAttribute("aria-selected", "false");
    active = i;
    if (i >= 0 && rows[i]) {
      rows[i].setAttribute("aria-selected", "true"); rows[i].scrollIntoView({ block: "nearest" });
      input.setAttribute("aria-activedescendant", rows[i].id);
    } else input.removeAttribute("aria-activedescendant");
  }

  function render() {
    var q = input.value.trim();
    if (!q || !CollegeSearch.compile(q)) { status.textContent = ""; return close(); }
    if (!everyone) { status.textContent = loading ? "Loading every college…" : ""; return; }
    var found = CollegeSearch.search(everyone, q, { limit: SHOW });
    shown = found.items.map(function (e) { return { href: CollegeSearch.link(e), e: e }; });
    var h = shown.map(function (x, i) {
      var e = x.e;
      return '<li role="option" id="finder-' + i + '" aria-selected="false" data-href="' + esc(x.href) + '"><b>' + esc(e.name) + "</b>" +
        (e.nirf ? '<span class="tag">NIRF data</span>' : "") +
        "<small>" + esc([e.district, e.state].filter(Boolean).join(", ")) + "</small></li>";
    }).join("");
    if (found.total > SHOW) {
      shown.push({ href: allUrl(q) });
      h += '<li role="option" class="all" id="finder-' + (shown.length - 1) + '" aria-selected="false" data-href="' + esc(allUrl(q)) +
        '">See all ' + found.total.toLocaleString("en-IN") + " matches</li>";
    }
    list.innerHTML = h; active = -1;
    list.hidden = !shown.length;
    input.setAttribute("aria-expanded", shown.length ? "true" : "false");
    status.textContent = found.total ? found.total.toLocaleString("en-IN") + (found.total === 1 ? " match." : " matches.")
      : "No college matches. Try part of the name, or the city.";
  }

  function start() {
    if (everyone || loading) return;
    loading = true; status.textContent = input.value.trim() ? "Loading every college…" : "";
    CollegeSearch.loadAll().then(function (rows) { everyone = rows; loading = false; status.textContent = ""; render(); },
      function () { loading = false; status.textContent = "Could not load the full list. Search still works from the colleges page."; });
  }

  input.addEventListener("focus", start);
  input.addEventListener("input", function () { start(); clearTimeout(timer); timer = setTimeout(render, 120); });
  input.addEventListener("keydown", function (e) {
    if (e.key === "ArrowDown" && shown.length) { e.preventDefault(); mark(active + 1 >= shown.length ? 0 : active + 1); }
    else if (e.key === "ArrowUp" && shown.length) { e.preventDefault(); mark(active <= 0 ? shown.length - 1 : active - 1); }
    else if (e.key === "Escape") close();
  });
  input.addEventListener("blur", function () { setTimeout(close, 150); });
  list.addEventListener("mousedown", function (e) { e.preventDefault(); });
  list.addEventListener("click", function (e) {
    var li = e.target.closest("li");
    if (li) location.href = li.dataset.href;
  });
  form.addEventListener("submit", function (e) {
    var q = input.value.trim();
    if (!q) return;
    e.preventDefault();
    location.href = active >= 0 && shown[active] ? shown[active].href : allUrl(q);
  });
})();
