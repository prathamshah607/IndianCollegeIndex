// Run after building a D1 release: node check/check_rank_worker.mjs
import assert from "node:assert/strict";
import { basename } from "node:path";
import { fileURLToPath } from "node:url";
import { Worker as NodeWorker } from "node:worker_threads";
import { test } from "node:test";
import { openRelease } from "./d1_release.cjs";
import { namedRows, programmeQuery, RankDatabase, rankLink, rankQueries, readCatalogue, readRankLink,
         tableColumnsQuery } from "../site/static/rank-query.js";

const staticDir = new URL("../site/static/", import.meta.url);
const storage = openRelease(process.env.RANK_DIST);
const files = storage.prepare("SELECT path FROM resources WHERE path GLOB '/data/rank/*'").all()
  .map(({ path }) => basename(path));
storage.close();
const fetched = [];

function databaseUrl(name) {
  const matches = files.filter(file => file.startsWith(`${name}.`) && file.endsWith(".sqlite.gz"));
  assert.equal(matches.length, 1, `Build the site to create the ${name} database before running this check`);
  return `https://rank.test/data/rank/${matches[0]}`;
}

// Run the browser worker with the local D1 release in place of HTTP.
globalThis.Worker = class {
  #thread;

  constructor(url) {
    this.#thread = new NodeWorker(`
      const { parentPort, workerData } = require("node:worker_threads");
      const { fileURLToPath, pathToFileURL } = require("node:url");
      const { openRelease, readBody } = require(workerData.reader);
      const storage = openRelease(process.env.RANK_DIST);
      globalThis.self = globalThis;
      globalThis.location = pathToFileURL(workerData.worker);
      globalThis.postMessage = data => parentPort.postMessage(data);
      globalThis.importScripts = url => { globalThis.initSqlJs = require(fileURLToPath(url)); };
      globalThis.fetch = async url => {
        const path = new URL(url).pathname;
        parentPort.postMessage({ fetched: path });
        return new Response(readBody(storage, path));
      };
      require(workerData.worker);
      parentPort.on("message", data => globalThis.onmessage({ data }));
    `, { eval: true, workerData: { worker: fileURLToPath(url),
      reader: fileURLToPath(new URL("./d1_release.cjs", import.meta.url)) } });
  }

  addEventListener(type, receive) {
    this.#thread.on(type, value => {
      if (type === "message" && value.fetched) fetched.push(basename(value.fetched));
      else receive(type === "message" ? { data: value } : value);
    });
  }

  postMessage(message) { this.#thread.postMessage(message); }
  terminate() { this.#thread.terminate(); }
};

const config = {
  workerUrl: new URL("rank-worker.js", staticDir).href,
  loaderUrl: new URL("vendor/sql-wasm.js", staticDir).href,
  wasmUrl: fileURLToPath(new URL("vendor/sql-wasm.wasm", staticDir)),
  databaseUrl: databaseUrl("core"),
};

test("ranking form loads selected figures and matches the full SQL database", async t => {
  const form = new RankDatabase({ ...config, databaseUrl: databaseUrl("form") });
  const full = new RankDatabase(config);
  t.after(() => { form.close(); full.close(); });

  const offset = fetched.length;
  const catalogue = await readCatalogue(form);
  assert.match(fetched[offset], /^form\./);
  assert.equal(fetched.length - offset, 1);

  const filters = { year: "2025", figures: [{ figure: "students", order: "high" }] };
  const queries = rankQueries(filters);
  const options = { figures: ["students"], withCsv: true };
  const [results, missing] = await Promise.all([form.query(queries.results, options), form.query(queries.missing, options)]);
  assert.deepEqual(fetched.slice(offset + 1), [files.find(file => file.startsWith("students."))]);
  assert.ok(results.rowCount > 0 && missing.rowCount > 0);
  for (const [name, result] of Object.entries({ results, missing })) {
    const expected = await full.query(queries[name], { withCsv: true });
    assert.deepEqual(result.rows, expected.rows);
    assert.equal(await result.file.text(), await expected.file.text());
  }
  assert.deepEqual(catalogue, await readCatalogue(full));

  const second = rankQueries({ ...filters, year: "recent", figures: [...filters.figures, { figure: "faculty", order: "low" }] });
  const nextOffset = fetched.length;
  const next = await form.query(second.results, { figures: ["students", "faculty"] });
  assert.deepEqual(fetched.slice(nextOffset), [files.find(file => file.startsWith("faculty."))]);
  assert.deepEqual(next.rows, (await full.query(second.results)).rows);
});

test("ranking worker with the exported SQLite database", async t => {
  const db = new RankDatabase(config);
  t.after(() => db.close());
  const opened = await db.load();
  t.diagnostic(`Opened the database in ${opened.elapsedMs.toFixed(1)} ms`);
  const catalogue = await readCatalogue(db);
  assert.equal(catalogue.years[0].ranking_year >= 2025, true);
  assert.ok(catalogue.groups.some(row => row.college_id === "U-0105" && row.grp === "IIIT"));

  const examples = [
    ["Maharashtra library spending", 52, "library_spend", { state: "Maharashtra" }],
    ["IIT four-year median salary", 23, "median_salary_ug4", { group: "IIT", category: "Engineering" }],
    ["IIM students per teacher", 21, "students_per_faculty", { group: "IIM", category: "Management", order: "low" }],
  ];
  for (const [name, expected, figure, { order = "high", ...filters }] of examples) {
    await t.test(name, async () => {
      const sql = rankQueries({ year: 2025, figures: [{ figure, order }], ...filters });
      const result = await db.query(sql.results);
      assert.equal(result.rowCount, expected);
      const rows = namedRows(result);
      assert.equal(new Set(rows.map(row => row.college_id)).size, expected);
      for (const [index, row] of rows.entries()) {
        assert.ok(row[`${figure}_filing_url`].startsWith("/college/"));
        assert.ok(row[`${figure}_pdf_url`].startsWith("https://"));
        const previous = rows[index - 1];
        if (previous) assert.ok(order === "low" ? previous[figure] <= row[figure] : previous[figure] >= row[figure]);
        const tied = previous?.[figure] === row[figure];
        assert.equal(row.position, tied ? previous.position : index + 1);
      }
      t.diagnostic(`${name} returned ${result.rowCount} rows in ${result.elapsedMs.toFixed(1)} ms`);
    });
  }

  await t.test("selection, missing values, multiple figures and programmes", async () => {
    const only = { collegeIds: ["U-0306"], figures: [{ figure: "library_spend" }], year: 2019 };
    const missing = namedRows(await db.query(rankQueries(only).missing));
    assert.deepEqual(missing.map(({ college_id, filed, has_1 }) => [college_id, filed, has_1]), [["U-0306", 1, 0]]);
    const older = { ...only, year: "recent", figures: [{ figure: "students" }, { figure: "faculty", order: "low" }] };
    const [row] = namedRows(await db.query(rankQueries(older).results));
    assert.ok(row.students && row.faculty);
    assert.match(row.students_filing, / 2025$/);
    assert.match(row.faculty_filing, / 2025$/);
    const programmes = namedRows(await db.query(programmeQuery({ group: "IIM", category: "Management", year: 2025 })));
    assert.equal(programmes[0].programme, "pg2");

    const selection = { group: "IIM", category: "Management", year: 2025, figures: older.figures };
    const ranked = async (method, top) => namedRows(await db.query(rankQueries({ ...selection, method, top }).results));
    const averaged = await ranked("average");
    assert.ok(averaged.length > 10);
    for (const [index, entry] of averaged.entries()) {
      assert.equal(entry.average_position, (entry.students_position + entry.faculty_position) / 2);
      if (index) assert.ok(averaged[index - 1].average_position <= entry.average_position);
    }
    const first = await ranked("first");
    assert.deepEqual(first.map(entry => entry.position), first.map(entry => entry.students_position));
    const top = await ranked("top", "10");
    assert.deepEqual(top.map(entry => entry.college_id), averaged
      .filter(entry => entry.students_position <= 10 && entry.faculty_position <= 10).map(entry => entry.college_id));
  });

  await t.test("read-only SQL, row limits, and aggregates", async () => {
    assert.deepEqual((await db.query("/* comment */ SELECT ';' AS text; -- another comment")).rows, [[";"]]);
    await assert.rejects(db.query("SELECT 1; SELECT 2;"), /one SQL query/);
    await assert.rejects(db.query("DELETE FROM figures"), /read-only/);
    await assert.rejects(db.query("WITH x AS (SELECT 1) DELETE FROM figures WHERE figure IN (SELECT * FROM x)"), /read-only/);
    await assert.rejects(db.query("SELECT nonexistent FROM figures"), /no column called nonexistent/);
    const sample = "WITH x(v) AS (VALUES (1), (2), (3), (4), (NULL)) SELECT median(v), percentile(v, 75) FROM x";
    assert.deepEqual((await db.query(sample)).rows, [[2.5, 3.25]]);
    assert.deepEqual((await db.query("SELECT median(NULL), percentile(NULL, 50)")).rows, [[null, null]]);
    assert.deepEqual((await db.query("SELECT median(value), percentile(value, 50) FROM figure_values WHERE 0")).rows,
                     [[null, null]]);
    const result = await db.query("SELECT filing_id FROM latest ORDER BY filing_id");
    assert.equal(result.rows.length, 1000);
    assert.ok(result.rowCount > 1000);
  });

  await t.test("CSV preserves all result rows and exact numbers", async () => {
    const result = await db.query("SELECT filing_id FROM latest ORDER BY filing_id", { withCsv: true });
    const lines = (await result.file.text()).trimEnd().split("\r\n");
    assert.equal(result.rows.length, 1000);
    assert.equal(lines.length, result.rowCount + 1);
    assert.equal(lines[0], "filing_id");
    assert.equal(lines[1], String(result.rows[0][0]));
    const sample = await db.query(`SELECT 9007199254740993 AS id, 'a,"b"' AS label, '=1+1' AS written`, { withCsv: true });
    assert.equal(await sample.file.text(), `id,label,written\r\n9007199254740993,"a,""b""",'=1+1\r\n`);
    const random = await db.query("SELECT random() AS x", { withCsv: true });
    assert.equal((await random.file.text()).trimEnd().split("\r\n")[1], String(random.rows[0][0]));
  });

  await t.test("table reference and link round trips", async () => {
    const columns = namedRows(await db.query(tableColumnsQuery(["filings", "latest"])));
    assert.ok(columns.some(row => row.table_name === "filings" && row.column_name === "pdf_url"));
    assert.ok(columns.some(row => row.table_name === "latest" && row.column_name === "median_salary_ug4"));
    const form = { collegeSlugs: ["vellore-institute-of-technology"], groupChips: ["IIT"], category: "Engineering",
                   year: "recent", state: "Maharashtra", management: "government", method: "top", top: "10",
                   figures: [{ figure: "median_salary_ug4", order: "high" }, { figure: "faculty", order: "low" }] };
    assert.deepEqual(readRankLink(rankLink(form)), { sql: null, ...form });
    const sql = "SELECT 'a&b' AS title;\n-- a note";
    assert.equal(readRankLink(rankLink({ sql })).sql, sql);
  });

  await t.test("eight-second timeout and automatic restart", async () => {
    const started = performance.now();
    await assert.rejects(db.query(`
      WITH RECURSIVE n(x) AS (VALUES (1) UNION ALL SELECT x + 1 FROM n WHERE x < 1000000000)
      SELECT sum(x) FROM n;
    `), /took too long/);
    const elapsed = performance.now() - started;
    assert.ok(elapsed >= 7900 && elapsed < 10000, `Timeout fired after ${elapsed.toFixed(0)} ms`);
    assert.deepEqual((await db.query("SELECT 42")).rows, [[42]]);
    t.diagnostic(`Stopped the slow query after ${(elapsed / 1000).toFixed(2)} s and ran the next query successfully`);
  });
});
