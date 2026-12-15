/* The one college search for the whole site. Every box that looks up a college (the top search, the A-Z list, the state
   lists, the map, compare, rank, a university's affiliated colleges) goes through this file, so they all understand the
   same things:

   - capitals, accents, dots and apostrophes do not matter:  "st. xavier's"  =  "St Xaviers"
   - a word matches by its beginning:  "tech"  finds  "Technology"
   - initials work:  "iit", "nit", "aiims", "bits"  find  "Indian Institute of Technology", ...  (made from the name)
   - spelled-out short forms and old city names work:  "govt" = "government",  "bombay" = "mumbai",  "trichy" = ...
   - every word typed must match, in any order:  "engineering pune"  finds  "College of Engineering, Pune"

   To teach it a new short form or city name, add it to SAME_WORD below. Nothing else needs to change. Nothing here
   alters the data: it only decides which names a typed query matches. */
(function (root) {
  "use strict";

  var STOP = { of: 1, and: 1, the: 1, for: 1, in: 1, at: 1, a: 1, an: 1 };

  /* Words that mean the same thing. Each list was checked against the AISHE names and districts on 15 December 2026:
     at least one spelling is in use there. Short forms that are only the start of the long word (tech, univ, pharm, med,
     sci, edu, dept) are not listed: matching by the beginning of a word already finds them. */
  var SAME_WORD = [
    ["government", "govt"], ["engineering", "engg"], ["institute", "instt"], ["management", "mgmt", "mgt"],
    ["shri", "sri", "shree", "sree"], ["saint", "st"], ["doctor", "dr"],
    // old and new spellings of cities (the names in the list are as the government writes them today or used to)
    ["mumbai", "bombay"], ["chennai", "madras"], ["kolkata", "calcutta"], ["bengaluru", "bangalore"], ["pune", "poona"],
    ["visakhapatnam", "vizag", "visakhapatanam"], ["kochi", "cochin"], ["thiruvananthapuram", "trivandrum"],
    ["vadodara", "baroda"], ["gurugram", "gurgaon"], ["tiruchirappalli", "trichy", "tiruchirapalli"],
    ["prayagraj", "allahabad"], ["varanasi", "benares", "banaras"], ["odisha", "orissa"], ["shimla", "simla"],
    ["mysuru", "mysore"], ["mangaluru", "mangalore"], ["puducherry", "pondicherry"], ["kozhikode", "calicut"],
    ["belagavi", "belgaum"], ["hubballi", "hubli"], ["kalaburagi", "gulbarga"], ["vijayapura", "bijapur"],
    ["ballari", "bellary"], ["shivamogga", "shimoga"], ["tumakuru", "tumkur"], ["nashik", "nasik"],
    ["thoothukudi", "tuticorin"], ["thrissur", "trichur"], ["kanniyakumari", "kanyakumari"],
    ["bhubaneswar", "bhubaneshwar"], ["ahmedabad", "ahmadabad"], ["tirupati", "tirupathi"],
    ["alappuzha", "alleppey"], ["kollam", "quilon"], ["palakkad", "palghat"], ["jalandhar", "jullundur"]
  ];
  /* Meaning the same, but a weaker match: shown after names that spell the word the way it was typed. */
  var NEARLY_SAME = [["college", "mahavidyalaya"]];

  var WORD_PENALTY = 10, NEARLY_PENALTY = 20;     // a tier apart from exact (0) and beginning-of-word (1) matches
  var sameAs = {};
  function addGroups(groups, penalty) {
    groups.forEach(function (g) {
      g.forEach(function (w) {
        sameAs[w] = (sameAs[w] || []).concat(g.filter(function (o) { return o !== w; }).map(function (o) { return { w: o, pen: penalty }; }));
      });
    });
  }
  addGroups(SAME_WORD, WORD_PENALTY);
  addGroups(NEARLY_SAME, NEARLY_PENALTY);

  var NON_ASCII = /[^\x00-\x7f]/;
  function clean(text) {
    var s = String(text == null ? "" : text).toLowerCase();
    if (NON_ASCII.test(s) && s.normalize) s = s.normalize("NFKD").replace(/[\u0300-\u036f]/g, "");
    return s.replace(/&/g, " and ").replace(/[`\u2018\u2019']/g, "");
  }
  var NOT_ALNUM = /[^a-z0-9]+/;
  function split(cleaned) { return cleaned.split(NOT_ALNUM).filter(Boolean); }
  /* "B.K.Modi" -> ["bkmodi"]: dots and apostrophes vanish. What a person types is read this way. */
  function words(text) { return split(clean(text).replace(/\./g, "")); }
  /* "B.K.Modi" -> ["b", "k", "modi"]: dots split. Names are also read this way, so "bk modi" finds them. */
  function splitWords(text) { return split(clean(text)); }

  /* Get a name ready to be searched. names: the name, or [name, other names...]; place: city, district, state, as text.
     rank: higher shows first among equal matches (the site gives colleges with NIRF figures 1). */
  var placeWords = {};                                  // "Pune Maharashtra" -> its words, worked out once
  function prepare(names, place, rank) {
    names = [].concat(names);
    var list = [];
    function add(w) { if (w && list.indexOf(w) < 0) list.push(w); }
    names.forEach(function (name) {
      var c = clean(name), parts = split(c), whole = split(c.replace(/\./g, "")), run = "", initials = "";
      whole.forEach(add);
      parts.forEach(function (w) {
        add(w);
        if (w.length === 1) run += w; else { if (run.length > 1) add(run); run = ""; }
        if (!STOP[w]) initials += w.charAt(0);
      });
      if (run.length > 1) add(run);                       // "B K Modi" -> "bk"
      if (initials.length > 1) add(initials);             // "Indian Institute of Technology Bombay" -> "iitb"
    });
    place = place || "";
    (placeWords[place] || (placeWords[place] = words(place).concat(splitWords(place)))).forEach(add);
    return { w: list, len: words(names[0]).length, rank: rank || 0 };
  }

  /* A typed query, ready to test names against. Returns null when nothing searchable was typed. */
  function compile(query) {
    var ws = words(query);
    if (ws.length > 1) ws = ws.filter(function (w) { return !STOP[w]; });
    if (!ws.length) return null;
    return ws.map(function (w) { return [{ w: w, pen: 0 }].concat(sameAs[w] || []); });
  }

  /* How well a prepared name matches a compiled query: 0 is best, -1 is no match. Every typed word must match. */
  function score(entry, cq) {
    var total = 0;
    for (var i = 0; i < cq.length; i++) {
      var best = Infinity, alts = cq[i];
      for (var j = 0; j < alts.length && best > alts[j].pen; j++) {
        var a = alts[j].w, pen = alts[j].pen;
        for (var k = 0; k < entry.w.length; k++) {
          var w = entry.w[k];
          if (w === a) { best = Math.min(best, pen); break; }                              // the word itself
          if (best > pen + 1 && w.lastIndexOf(a, 0) === 0) best = pen + 1;                 // or its beginning
        }
      }
      if (best === Infinity) return -1;
      total += best;
    }
    return total;
  }

  /* The best matches among prepared entries, best first. opts.filter(entry) narrows; opts.limit caps what is returned.
     Returns {total: how many matched, items: the first `limit` of them}. */
  function search(entries, query, opts) {
    opts = opts || {};
    var cq = compile(query), hits = [];
    if (!cq) return { total: 0, items: [] };
    for (var i = 0; i < entries.length; i++) {
      var e = entries[i];
      if (opts.filter && !opts.filter(e)) continue;
      var s = score(e, cq);
      if (s >= 0) hits.push({ e: e, s: s, i: i });
    }
    hits.sort(function (a, b) {          // spelled as typed (or its beginning) first; then NIRF colleges; then the closer match
      return Math.floor(a.s / 10) - Math.floor(b.s / 10) || b.e.rank - a.e.rank || a.s - b.s || a.e.len - b.e.len || a.i - b.i;
    });
    var items = hits.map(function (h) { return h.e; });
    return { total: items.length, items: opts.limit ? items.slice(0, opts.limit) : items };
  }

  /* Every institution in India (data/search.json), prepared. Loaded once, on first use, and kept. Each entry has
     .name, .district, .state, .code, .nirf (the slug of its NIRF college page, or ""). */
  var everyone;
  function loadAll(url) {
    if (!everyone) {
      everyone = fetch(url || "/data/search.json").then(function (r) { if (!r.ok) throw new Error("search index"); return r.json(); })
        .then(function (doc) {
          return doc.rows.map(function (r) {
            var e = prepare([r[0]].concat(r[5] ? [r[5]] : []), r[1] + " " + doc.states[r[2]], r[4] ? 1 : 0);
            e.name = r[0]; e.district = r[1]; e.state = doc.states[r[2]]; e.state_slug = doc.slugs[r[2]]; e.code = r[3]; e.nirf = r[4]; e.type = r[6];
            return e;
          });
        });
      everyone.catch(function () { everyone = null; });
    }
    return everyone;
  }

  /* Where an institution from loadAll() opens: its NIRF college page if it has one, else its directory entry. */
  function link(e) {
    return e.nirf ? "/college/" + e.nirf + "/" : "/directory/view/?s=" + e.state_slug + "&c=" + encodeURIComponent(e.code);
  }

  var api = { link: link, words: words, prepare: prepare, compile: compile, score: score, search: search, loadAll: loadAll };
  root.CollegeSearch = api;
  if (typeof module !== "undefined" && module.exports) module.exports = api;
})(typeof window !== "undefined" ? window : this);
