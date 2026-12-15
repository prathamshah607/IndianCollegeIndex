// Map page: all colleges, grouped into circles when zoomed out. Data: /data/map.geojson (made by build_site.py).
// Tiles and style: OpenFreeMap (free, no key). "Near me" works out distances in the browser; nothing is sent.
(function () {
  "use strict";
  var all = null, map = null, currentPopup = null;
  var params = new URLSearchParams(location.search);
  var search = document.getElementById("college-search"), results = document.getElementById("search-results");
  var status = document.getElementById("search-status"), nearby = document.getElementById("nearby");
  var nearButton = document.getElementById("near");
  function hideNearby() { nearby.hidden = true; nearButton.setAttribute("aria-expanded", "false"); }

  function esc(s) {
    return String(s).replace(/[&<>"]/g, function (c) { return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]; });
  }
  function km(a, b, c, d) {
    var r = Math.PI / 180, x = Math.sin((c - a) * r / 2) ** 2 + Math.cos(a * r) * Math.cos(c * r) * Math.sin((d - b) * r / 2) ** 2;
    return 6371 * 2 * Math.asin(Math.sqrt(x));
  }
  function shown() {
    var s = document.getElementById("subject").value;
    return { type: "FeatureCollection", features: all.features.filter(function (f) {
      return !s || f.properties.k.split(",").indexOf(s) >= 0;
    }) };
  }
  // how exact the dot is; nothing to say when it is on the campus
  function where(p) {
    return p.p === "district" ? "dot at centre of " + p.d + " district" : p.p === "city" ? "dot at town centre" : "";
  }
  function line(p, dist) {
    return "<li><a href=\"" + esc(p.u) + "\"><b>" + esc(p.n) + "</b><small>" + esc(p.c) + ", " + esc(p.s) +
      (dist !== undefined ? " · " + dist.toFixed(0) + " km away" : "") +
      (where(p) ? " · " + esc(where(p)) : "") + "</small></a></li>";
  }
  // the dot is moved low on the map and the pop-up opens above it, so a long list is never cut off
  function popup(at, props, zoom) {
    var to = { center: at, offset: [0, map.getContainer().clientHeight * 0.3] };
    if (zoom) { to.zoom = zoom; to.duration = 0; }
    map.easeTo(to);
    if (currentPopup) currentPopup.remove();
    currentPopup = new maplibregl.Popup({ maxWidth: "300px", anchor: "bottom", offset: 12 }).setLngLat(at)
      .setHTML("<ul class=\"links\">" + props.map(function (p) { return line(p); }).join("") + "</ul>").addTo(map);
  }
  function zoomFor(p) { return p === "campus" ? 14 : p === "city" ? 11 : 9; }
  function matches() {
    var q = search.value.trim().toLocaleLowerCase();
    if (!q || !all) return [];
    var words = q.split(/\s+/);
    return shown().features.filter(function (f) {
      var p = f.properties, text = (p.n + " " + p.c + " " + p.s).toLocaleLowerCase();
      return words.every(function (word) { return text.indexOf(word) !== -1; });
    });
  }
  function updateSearch() {
    results.replaceChildren();
    if (!search.value.trim() || !all) { results.hidden = true; status.textContent = ""; return; }
    var found = matches();
    status.textContent = found.length ? found.length + (found.length === 1 ? " college found" : " colleges found") +
      (found.length > 30 ? " · showing first 30" : "") : "No matching colleges with map locations.";
    found.slice(0, 30).forEach(function (f) {
      var p = f.properties, button = document.createElement("button"), title = document.createElement("strong"), detail = document.createElement("small");
      button.type = "button"; title.textContent = p.n;
      detail.textContent = p.c + ", " + p.s + (where(p) ? " · " + where(p) : "");
      button.append(title, detail);
      button.addEventListener("click", function () { selectCollege(f); });
      results.appendChild(button);
    });
    results.hidden = !found.length;
  }
  function selectCollege(f) {
    if (!map || !map.getSource("c")) { status.textContent = "The map is still loading. Try again in a moment."; return; }
    results.hidden = true; hideNearby(); status.textContent = "";
    search.value = f.properties.n;
    popup(f.geometry.coordinates, [f.properties], zoomFor(f.properties.p));
  }
  function fail() {
    status.textContent = "The map could not be loaded. You can browse colleges using the link above.";
  }

  search.addEventListener("input", function () { hideNearby(); updateSearch(); });
  search.addEventListener("keydown", function (e) { if (e.key === "Escape") { results.hidden = true; status.textContent = ""; } });
  document.getElementById("map-search").addEventListener("submit", function (e) {
    e.preventDefault();
    var found = matches();
    if (found.length) selectCollege(found[0]); else updateSearch();
  });

  fetch("/data/map.geojson").then(function (r) { if (!r.ok) throw new Error("Map data unavailable"); return r.json(); }).then(function (data) {
    all = data;
    map = new maplibregl.Map({ container: "map", style: "https://tiles.openfreemap.org/styles/liberty",
      center: [79, 22.5], zoom: window.innerWidth < 600 ? 3.3 : 4, cooperativeGestures: window.innerWidth < 600 });
    map.addControl(new maplibregl.NavigationControl({ showCompass: false }));
    map.on("load", function () {
      map.addSource("c", { type: "geojson", data: shown(), cluster: true, clusterRadius: 42, clusterMaxZoom: 16 });
      map.addLayer({ id: "groups", type: "circle", source: "c", filter: ["has", "point_count"], paint: {
        "circle-color": "#257de0", "circle-opacity": 0.9, "circle-stroke-color": "#fff", "circle-stroke-width": 2,
        "circle-radius": ["step", ["get", "point_count"], 14, 10, 18, 50, 24] } });
      map.addLayer({ id: "group-count", type: "symbol", source: "c", filter: ["has", "point_count"], layout: {
        "text-field": ["get", "point_count_abbreviated"], "text-size": 13, "text-font": ["Noto Sans Bold"] },
        paint: { "text-color": "#fff" } });
      map.addLayer({ id: "one", type: "circle", source: "c", filter: ["!", ["has", "point_count"]], paint: {
        "circle-color": ["match", ["get", "p"], "campus", "#257de0", "#ffffff"], "circle-radius": 7,
        "circle-stroke-color": ["match", ["get", "p"], "campus", "#ffffff", "#257de0"], "circle-stroke-width": 3 } });

      map.on("click", "groups", function (e) {
        var f = e.features[0], src = map.getSource("c"), id = f.properties.cluster_id;
        src.getClusterExpansionZoom(id).then(function (z) {
          if (z <= 15) { map.easeTo({ center: f.geometry.coordinates, zoom: z + 0.5 }); return; }
          // colleges on the very same spot (a district centre) never come apart: list them
          src.getClusterLeaves(id, f.properties.point_count, 0).then(function (leaves) {
            popup(f.geometry.coordinates, leaves.map(function (x) { return x.properties; }));
          });
        });
      });
      map.on("click", "one", function (e) {
        // dots can touch or overlap: list every one under the finger
        var pt = e.point, fs = map.queryRenderedFeatures([[pt.x - 6, pt.y - 6], [pt.x + 6, pt.y + 6]], { layers: ["one"] });
        var seen = {}, list = [];
        fs.forEach(function (f) { if (!seen[f.properties.u]) { seen[f.properties.u] = 1; list.push(f.properties); } });
        popup(e.features[0].geometry.coordinates, list);
      });
      ["groups", "one"].forEach(function (l) {
        map.on("mouseenter", l, function () { map.getCanvas().style.cursor = "pointer"; });
        map.on("mouseleave", l, function () { map.getCanvas().style.cursor = ""; });
      });
      // /map/?c=slug : open on one college (link from its page)
      var want = params.get("c");
      if (want) {
        var f = all.features.find(function (x) { return x.properties.u === "/college/" + want + "/"; });
        if (f) {
          popup(f.geometry.coordinates, [f.properties], zoomFor(f.properties.p));
        }
      }
    });
    document.getElementById("subject").addEventListener("change", function () {
      if (map.getSource("c")) map.getSource("c").setData(shown());
      updateSearch();
      hideNearby();
    });
    updateSearch();
  }).catch(fail);

  nearButton.addEventListener("click", function () {
    var out = document.getElementById("nearby");
    if (!out.hidden) { hideNearby(); return; }
    results.hidden = true; status.textContent = ""; out.hidden = false;
    nearButton.setAttribute("aria-expanded", "true");
    if (!all) { out.innerHTML = "<p>The map is still loading. Try again in a moment.</p>"; return; }
    if (!navigator.geolocation) { out.innerHTML = "<p>Your browser cannot share its location.</p>"; return; }
    out.innerHTML = "<p>Finding your location…</p>";
    navigator.geolocation.getCurrentPosition(function (pos) {
      var la = pos.coords.latitude, lo = pos.coords.longitude;
      var list = shown().features.map(function (f) {
        return [km(la, lo, f.geometry.coordinates[1], f.geometry.coordinates[0]), f.properties];
      }).sort(function (a, b) { return a[0] - b[0]; });
      var exact = list.filter(function (x) { return x[1].p === "campus"; }).slice(0, 15);
      // a district or town centre says nothing about the real distance: list these apart, with no km
      var rough = list.filter(function (x) { return x[1].p !== "campus" && x[0] <= 40; });
      out.innerHTML = "<h2>Nearest to you</h2><ul class=\"links\">" +
        exact.map(function (x) { return line(x[1], x[0]); }).join("") + "</ul>" +
        (rough.length ? "<h3>Also in your area</h3><p class=\"source\">" + rough.length + " colleges whose exact " +
          "location we do not have, so no distance is shown.</p><ul class=\"links\">" +
          rough.map(function (x) { return line(x[1]); }).join("") + "</ul>" : "");
      if (map) map.flyTo({ center: [lo, la], zoom: 9 });
    }, function () { out.innerHTML = "<p>Location was not shared. You can still zoom the map, or <a href=\"/states/\">browse by state</a>.</p>"; },
    { enableHighAccuracy: false, timeout: 15000, maximumAge: 600000 });
  });
})();
