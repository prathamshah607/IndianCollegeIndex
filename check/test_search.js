// Tests for the site's one college search (site/static/search.js), against the real all-India index.
//   node check/test_search.js [path to search.json]      (defaults to the index in the D1 release)
const fs = require("node:fs"), assert = require("node:assert");
const { gunzipSync } = require("node:zlib");
const { openRelease, readBody } = require("./d1_release.cjs");
const S = require("../site/static/search.js");
let payload;
if (process.argv[2]) {
  payload = fs.readFileSync(process.argv[2]);
} else {
  const db = openRelease();
  try {
    payload = gunzipSync(readBody(db, "/data/search.json"));
  } finally {
    db.close();
  }
}
const doc = JSON.parse(payload);
const t0 = Date.now();
const all = doc.rows.map(r => {
  const e = S.prepare([r[0]].concat(r[5] ? [r[5]] : []), r[1] + " " + doc.states[r[2]], r[4] ? 1 : 0);
  e.name = r[0]; e.district = r[1]; e.state = doc.states[r[2]]; e.code = r[3]; e.nirf = r[4]; return e;
});
console.log(`${all.length} institutions prepared in ${Date.now() - t0} ms`);

let failed = 0;
function check(label, fn) { try { fn(); console.log("ok   " + label); } catch (e) { failed++; console.log("FAIL " + label + "\n     " + e.message); } }
const top = (q, n = 5) => S.search(all, q, { limit: n }).items;
const names = (q, n = 5) => top(q, n).map(e => `${e.name} (${e.district}, ${e.state})`);
const finds = (q, re, n = 5) => check(`"${q}" finds ${re}`, () => assert(top(q, n).some(e => re.test(e.name + " " + e.nirf)), "got: " + names(q, n).join(" | ")));

// pure behaviour
check("words: case, dots, apostrophes, ampersand", () => {
  assert.deepStrictEqual(S.words("St. Xavier's  College & Co"), ["st", "xaviers", "college", "and", "co"]);
  assert.deepStrictEqual(S.words("Ångström  B.K.Modi"), ["angstrom", "bkmodi"]);
});
check("empty and stop-word-only queries search nothing", () => {
  assert.strictEqual(S.compile(""), null); assert.strictEqual(S.compile(" . ' "), null);
});
check("a query word that matches nothing rejects the name", () => {
  const e = S.prepare("Indian Institute of Technology Bombay", "Mumbai Maharashtra");
  assert(S.score(e, S.compile("iit bombay")) >= 0); assert.strictEqual(S.score(e, S.compile("iit delhi")), -1);
});
check("B.K.MODI is found as 'bk modi', 'b k modi' and 'b.k.modi'", () => {
  const e = S.prepare("B.K.MODI GOVERMENT PHARMACY COLLEGE, RAJKOT 212", "Rajkot Gujarat");
  for (const q of ["bk modi", "b k modi", "b.k.modi", "modi pharmacy rajkot"]) assert(S.score(e, S.compile(q)) >= 0, q);
});
check("exact words rank above beginnings, beginnings above synonyms", () => {
  const e = (n) => S.prepare(n, "");
  const cq = S.compile("mumbai");
  assert(S.score(e("Mumbai College"), cq) < S.score(e("Mumbaikar College"), cq));
  assert(S.score(e("Mumbaikar College"), cq) < S.score(e("Bombay College"), cq));
});

// real queries a student would type
finds("iit bombay", /Technology.*Bombay|Bombay.*Technology/i);
finds("iit madras", /Technology.*Madras|Technology.*Chennai/i);
finds("nit trichy", /National Institute of Technology.*Tiruchirappalli|Tiruchirappalli/i);
finds("aiims delhi", /All India Institute of Medical Sciences.*Delhi/i);
finds("aiims", /All India Institute of Medical Sciences/i);
finds("bits pilani", /Birla Institute of Technology and Science/i);
finds("iim ahmedabad", /Indian Institute of Management.*Ahmedabad/i);
finds("coep", /COEP/i);
finds("christ university bangalore", /Christ/i);
finds("st xaviers mumbai", /Xavier/i);
finds("st. xavier's college kolkata", /Xavier/i);
finds("saint xavier", /Xavier/i);
finds("govt engg college thrissur", /ENGG|Engineering/i);
finds("government college of engineering pune", /Engineering/i);
finds("ram lal anand", /Ram Lal Anand/i);
finds("jadavpur", /Jadavpur/i);
finds("calcutta university", /Calcutta|Kolkata/i);
finds("vizag engineering", /./);
check("old and new city names reach the same colleges", () => {
  const a = S.search(all, "engineering mysore").total, b = S.search(all, "engineering mysuru").total;
  assert(a > 0 && a === b, `${a} vs ${b}`);
});
check("NIRF colleges are listed first among equal matches", () => {
  const r = top("st xavier", 10); assert(r[0].nirf, "first result has no NIRF page: " + names("st xavier", 3).join(" | "));
});
check("a ten-letter nonsense word matches nothing", () => assert.strictEqual(S.search(all, "qzxwvbnmkj").total, 0));
check("a search over every institution takes under 200 ms", () => {
  const t = Date.now(); S.search(all, "government degree college", { limit: 30 }); const ms = Date.now() - t;
  assert(ms < 200, ms + " ms");
});

console.log(failed ? `\n${failed} FAILED` : "\nall passed");
process.exit(failed ? 1 : 0);
