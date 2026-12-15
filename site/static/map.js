// Map geometry stays small by using one weighted feature per AISHE district.
// The college names and directory links come from the existing site-wide search index.
(function () {
  "use strict";
  var all, map, currentPopup, listingIndex, searchTimer, searchFeatures = null, searchRun = 0, nearbyRun = 0;
  var params = new URLSearchParams(location.search);
  var canvas = document.getElementById("map"), subject = document.getElementById("subject");
  var search = document.getElementById("college-search"), results = document.getElementById("search-results");
  var status = document.getElementById("search-status"), nearby = document.getElementById("nearby");
  var nearButton = document.getElementById("near");
  var byUrl = new Map(), byDistrict = new Map();
  var number = new Intl.NumberFormat("en-IN");

  function hideNearby() {
    nearbyRun++;
    nearby.hidden = true;
    nearButton.setAttribute("aria-expanded", "false");
  }

  function km(a, b, c, d) {
    var r = Math.PI / 180, x = Math.sin((c - a) * r / 2) ** 2 + Math.cos(a * r) * Math.cos(c * r) * Math.sin((d - b) * r / 2) ** 2;
    return 6371 * 2 * Math.asin(Math.sqrt(x));
  }
  function inSubject(p) { return !subject.value || p.k.split(",").indexOf(subject.value) >= 0; }
  function shown() {
    return { type: "FeatureCollection", features: searchFeatures === null ?
      all.features.filter(function (f) { return inSubject(f.properties); }) : searchFeatures };
  }
  function refreshMap() {
    if (map && map.getSource("c")) map.getSource("c").setData(shown());
    if (currentPopup) { currentPopup.remove(); currentPopup = null; }
  }
  function featureFor(entry) {
    return { type: "Feature", geometry: entry.point.geometry, properties: entry.props };
  }
  function districtKey(p) { return JSON.stringify([p.s, p.d]); }
  function detail(p, distance) {
    var where = p.p === "district" ? "District centre" : p.p === "city" ? "Town centre" : "";
    return [p.p === "district" ? p.d : p.c, p.s, where,
      distance === undefined ? "" : number.format(Math.round(distance)) + " km away"].filter(Boolean).join(" · ");
  }
  function element(tag, label) {
    var el = document.createElement(tag);
    if (label) el.textContent = label;
    return el;
  }
  function renderList(out, rows) {
    if (!rows.length) return;
    var list = element("ul"), more = element("button", "Show more"), shown = 0;
    list.className = "links";
    more.type = "button";
    more.className = "map-more";
    function next() {
      rows.slice(shown, shown + 30).forEach(function (row) {
        var p = row[0], item = element("li"), link = element("a");
        link.href = p.u;
        link.append(element("b", p.n), element("small", detail(p, row[1])));
        item.append(link);
        list.append(item);
      });
      if (shown) list.children[shown].firstElementChild.focus();
      shown = list.children.length;
      more.hidden = shown >= rows.length;
    }
    out.append(list, more);
    more.addEventListener("click", next);
    next();
  }

  function listings() {
    if (listingIndex) return listingIndex;
    var directory = canvas.dataset.searchData ? CollegeSearch.loadAll(canvas.dataset.searchData) : Promise.resolve([]);
    listingIndex = directory.then(function (entries) {
      var districts = new Map(), people = [], aliases = new Map();
      entries.forEach(function (e) {
        var url = CollegeSearch.link(e);
        if (e.nirf) { aliases.set(url, e); return; }
        var key = districtKey({s: e.state, d: e.district}), f = byDistrict.get(key);
        if (!f) return;
        var p = { n: e.name, u: url, s: e.state, d: e.district, p: "district", k: "" };
        if (!districts.has(key)) districts.set(key, []);
        districts.get(key).push(p);
        people.push(Object.assign(e, { point: f, props: p }));
      });
      byUrl.forEach(function (f, url) {
        var p = f.properties, alias = aliases.get(url);
        var names = alias && alias.name !== p.n ? [p.n, alias.name] : p.n;
        var e = CollegeSearch.prepare(names, [p.c, p.d, p.s, alias && alias.district].filter(Boolean).join(" "), 1);
        people.push(Object.assign(e, { point: f, props: p }));
      });
      return { people: people, districts: districts };
    }).catch(function (err) { listingIndex = null; throw err; });
    return listingIndex;
  }

  async function renderMarkers(out, markers) {
    var districts = new Map();
    if (markers.some(p => p.w)) {
      var loading = element("p", "Loading listings…");
      out.append(loading);
      try {
        districts = (await listings()).districts;
        loading.remove();
      } catch {
        loading.textContent = "Could not load district listings.";
      }
    }
    renderList(out, markers.flatMap(p => p.w ? districts.get(districtKey(p)) || [] : [p]).map(p => [p]));
  }

  function zoomFor(p) { return p === "campus" ? 14 : p === "city" ? 11 : 9; }
  function popup(at, props, zoom) {
    var to = { center: at, offset: [0, map.getContainer().clientHeight * 0.3] };
    if (zoom) { to.zoom = zoom; to.duration = 0; }
    map.easeTo(to);
    if (currentPopup) currentPopup.remove();
    var box = element("div");
    currentPopup = new maplibregl.Popup({ maxWidth: "320px", anchor: "bottom", offset: 12 })
      .setLngLat(at).setDOMContent(box).addTo(map);
    if (props.some(p => p.w)) {
      var count = props.reduce((total, p) => total + (p.w || 1), 0);
      box.append(element("strong", number.format(count) + (count === 1 ? " institution" : " institutions")));
    }
    renderMarkers(box, props);
  }

  function selectCollege(entry) {
    if (!map || !map.getSource("c")) { status.textContent = "The map is still loading. Try again in a moment."; return; }
    results.hidden = true; hideNearby(); status.textContent = "";
    search.value = entry.props.n;
    searchFeatures = [featureFor(entry)];
    refreshMap();
    popup(entry.point.geometry.coordinates, [entry.props], zoomFor(entry.props.p));
  }

  async function updateSearch(submit, hideSuggestions) {
    var query = search.value.trim(), run = ++searchRun;
    results.replaceChildren();
    results.hidden = true;
    status.textContent = "";
    if (!all) return;
    if (!query) { searchFeatures = null; refreshMap(); return; }
    status.textContent = "Searching…";
    try {
      var data = await listings();
      if (run !== searchRun) return;
      var found = CollegeSearch.search(data.people, query, {filter: function (e) { return inSubject(e.props); }});
      searchFeatures = found.items.map(featureFor);
      refreshMap();
      if (submit && found.items.length) { selectCollege(found.items[0]); return; }
      status.textContent = found.total ? number.format(found.total) + (found.total === 1 ? " institution found" : " institutions found") +
        (found.total > 30 ? " · showing first 30" : "") : "No matching institutions on the map.";
      found.items.slice(0, 30).forEach(function (entry) {
        var button = element("button");
        button.type = "button";
        button.append(element("strong", entry.props.n), element("small", detail(entry.props)));
        button.addEventListener("click", function () { selectCollege(entry); });
        results.append(button);
      });
      results.hidden = !found.total || !!hideSuggestions;
    } catch {
      if (run === searchRun) status.textContent = "Could not load the college directory. Try searching again.";
    }
  }

  search.addEventListener("input", function () {
    hideNearby();
    searchRun++;
    clearTimeout(searchTimer);
    searchTimer = setTimeout(updateSearch, 120);
  });
  search.addEventListener("keydown", function (e) {
    if (e.key !== "Escape") return;
    searchRun++;
    clearTimeout(searchTimer);
    results.hidden = true; status.textContent = "";
    updateSearch(false, true);
  });
  document.getElementById("map-search").addEventListener("submit", function (e) {
    e.preventDefault();
    clearTimeout(searchTimer);
    updateSearch(true);
  });

  fetch(canvas.dataset.mapData).then(function (r) { if (!r.ok) throw new Error("Map data unavailable"); return r.json(); }).then(function (data) {
    all = data;
    all.features.forEach(function (f) {
      var p = f.properties;
      if (p.w) byDistrict.set(districtKey(p), f);
      else byUrl.set(p.u, f);
    });
    map = new maplibregl.Map({ container: "map", style: "https://tiles.openfreemap.org/styles/liberty",
      center: [79, 22.5], zoom: window.innerWidth < 600 ? 3.3 : 4, pitch: params.get("view") === "3d" ? 60 : 0, cooperativeGestures: window.innerWidth < 600 });
    map.addControl(new maplibregl.NavigationControl({ showCompass: false }));
    // "style.load" fires once the style file is parsed; "load" would also wait for the base-map tiles.
    map.once("style.load", function () {
      map.addSource("c", { type: "geojson", data: shown(), cluster: true, clusterRadius: 42, clusterMaxZoom: 16,
        clusterProperties: { total: ["+", ["coalesce", ["get", "w"], 1]] } });
      var count = ["coalesce", ["get", "total"], ["get", "w"], 1];
      var grouped = ["any", ["has", "point_count"], [">", count, 1]];
      map.addLayer({ id: "groups", type: "circle", source: "c", filter: grouped, paint: {
        "circle-color": "#2f6db0", "circle-opacity": 0.9, "circle-stroke-color": "#fff", "circle-stroke-width": 2,
        "circle-radius": ["step", count, 13, 10, 17, 50, 21, 250, 26, 1000, 31] } });
      map.addLayer({ id: "group-count", type: "symbol", source: "c", filter: grouped, layout: {
        "text-field": ["number-format", count, { "locale": "en-IN" }], "text-size": 12,
        "text-font": ["Noto Sans Bold"] }, paint: { "text-color": "#fff" } });
      map.addLayer({ id: "one", type: "circle", source: "c", filter: ["!", grouped], paint: {
        "circle-color": ["match", ["get", "p"], "campus", "#2f6db0", "#ffffff"], "circle-radius": 7,
        "circle-stroke-color": ["match", ["get", "p"], "campus", "#ffffff", "#2f6db0"], "circle-stroke-width": 3 } });

      map.on("click", async function (e) {
        var pt = e.point, hits = map.queryRenderedFeatures([[pt.x - 4, pt.y - 4], [pt.x + 4, pt.y + 4]],
          { layers: ["groups", "one"] });
        if (!hits.length) return;
        var f = hits[0], at = f.geometry.coordinates, id = f.properties.cluster_id, src = map.getSource("c");
        if (id !== undefined) {
          try {
            var z = await src.getClusterExpansionZoom(id);
            if (z <= 16) { map.easeTo({ center: at, zoom: z + 0.5 }); return; }
            var leaves = await src.getClusterLeaves(id, f.properties.point_count, 0);
            popup(at, leaves.map(x => x.properties));
          } catch {
            status.textContent = "Could not open that cluster. Try selecting it again.";
          }
          return;
        }
        var props = hits.map(x => x.properties).filter(p => p.cluster_id === undefined);
        popup(at, [...new Map(props.map(p => [p.u || districtKey(p), p])).values()]);
      });
      ["groups", "one"].forEach(function (l) {
        map.on("mouseenter", l, function () { map.getCanvas().style.cursor = "pointer"; });
        map.on("mouseleave", l, function () { map.getCanvas().style.cursor = ""; });
      });
      var want = byUrl.get("/college/" + params.get("c") + "/");
      if (want) popup(want.geometry.coordinates, [want.properties], zoomFor(want.properties.p));
    });
    subject.addEventListener("change", function () {
      hideNearby();
      updateSearch();
    });
    updateSearch();
  }).catch(function () {
    status.textContent = "The map could not be loaded. You can browse colleges using Search.";
  });

  nearButton.addEventListener("click", function () {
    if (!nearby.hidden) { hideNearby(); return; }
    clearTimeout(searchTimer);
    searchRun++;
    results.hidden = true; status.textContent = ""; nearby.hidden = false;
    nearButton.setAttribute("aria-expanded", "true");
    if (!all) { nearby.textContent = "The map is still loading. Try again in a moment."; return; }
    if (!navigator.geolocation) { nearby.textContent = "Your browser cannot share its location."; return; }
    var run = ++nearbyRun;
    nearby.textContent = "Finding your location…";
    navigator.geolocation.getCurrentPosition(function (pos) {
      if (run !== nearbyRun) return;
      var la = pos.coords.latitude, lo = pos.coords.longitude;
      var list = shown().features.map(({properties, geometry}) =>
        [properties, km(la, lo, geometry.coordinates[1], geometry.coordinates[0])]).sort((a, b) => a[1] - b[1]);
      var exact = list.filter(([p]) => p.p === "campus").slice(0, 15);
      var rough = list.filter(([p, distance]) => p.p !== "campus" && distance <= 40).map(([p]) => p);
      nearby.replaceChildren();
      if (exact.length) {
        nearby.append(element("h2", "Nearest mapped campuses"));
        renderList(nearby, exact);
      }
      if (rough.length) {
        var area = element("section");
        area.append(element("h2", "Also in your area"), element("p", "Approximate locations from district and town centres."));
        nearby.append(area);
        renderMarkers(area, rough);
      }
      if (!exact.length && !rough.length) nearby.textContent = "No mapped institutions in this area.";
      if (map) map.flyTo({ center: [lo, la], zoom: 9 });
    }, function () {
      if (run === nearbyRun) nearby.textContent = "Location was not shared. You can still search or zoom the map.";
    }, { enableHighAccuracy: false, timeout: 15000, maximumAge: 600000 });
  });
})();
