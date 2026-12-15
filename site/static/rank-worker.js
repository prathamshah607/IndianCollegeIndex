/* global importScripts, initSqlJs */

let database, databaseUrl;
const figureLoads = new Map();

class QueryError extends Error {}

async function readAsset(url) {
  if (typeof DecompressionStream !== "function") {
    throw new QueryError("This browser can’t open the ranking data. You can still use the individual figure pages.");
  }
  const response = await fetch(url);
  if (!response.ok || !response.body) throw new Error("Ranking data unavailable");
  return new Response(response.body.pipeThrough(new DecompressionStream("gzip")));
}

async function openDatabase({ databaseUrl: url, loaderUrl, wasmUrl }) {
  const start = performance.now();
  databaseUrl = new URL(url, self.location.href);
  const loadEngine = Promise.resolve().then(() => {
    importScripts(loaderUrl);
    return initSqlJs({ locateFile: () => wasmUrl });
  });
  const [SQL, bytes] = await Promise.all([loadEngine, readAsset(databaseUrl).then(response => response.arrayBuffer())]);
  const db = new SQL.Database(new Uint8Array(bytes));
  try {
    db.run("PRAGMA query_only = ON");
    db.exec("SELECT figure FROM figures LIMIT 1");
    addAggregates(db);
    database = db;
  } catch (error) {
    db.close();
    throw error;
  }
  return { elapsedMs: performance.now() - start };
}

async function importFigure(figure) {
  const file = database.exec("SELECT filename FROM figure_files WHERE figure = ?", [figure])[0];
  if (!file) return;
  const response = await readAsset(new URL(file.values[0][0], databaseUrl));
  const rows = await response.text();
  database.run("PRAGMA query_only = OFF");
  try {
    // Let SQLite parse the original numbers so large integers keep their precision.
    database.run(`INSERT INTO figure_values (filing_id, figure, period, value, is_latest)
        SELECT json_extract(value, '$[0]'), ?, json_extract(value, '$[1]'), json_extract(value, '$[2]'), 1
        FROM json_each(?)`, [figure, rows]);
  } finally {
    database.run("PRAGMA query_only = ON");
  }
}

function loadFigure(figure) {
  if (!figureLoads.has(figure)) {
    figureLoads.set(figure, importFigure(figure).catch(() => {
      figureLoads.delete(figure);
      throw new QueryError("Some ranking data couldn’t load. Try showing the ranking again.");
    }));
  }
  return figureLoads.get(figure);
}

function addNumber(values, value) {
  if (value === null) return;
  if (!Number.isFinite(value)) throw new Error("Median and percentile need numeric values.");
  values.push(value);
}

function quantile(values, percent) {
  if (!values.length) return null;
  values.sort((left, right) => left - right);
  const index = (values.length - 1) * percent / 100;
  const lower = values[Math.floor(index)];
  const upper = values[Math.ceil(index)];
  const fraction = index - Math.floor(index);
  return lower * (1 - fraction) + upper * fraction;
}

function addAggregates(db) {
  db.create_aggregate("median", {
    init: () => [],
    step: (values, value) => {
      addNumber(values, value);
      return values;
    },
    finalize: values => quantile(values, 50),
  });
  db.create_aggregate("percentile", {
    init: () => ({ values: [], percent: null }),
    step: (state, value, percent) => {
      if (!Number.isFinite(percent) || percent < 0 || percent > 100) {
        throw new Error("The percentile must be a number from 0 to 100.");
      }
      if (state.percent !== null && state.percent !== percent) {
        throw new Error("Use the same percentile number for every row in a group.");
      }
      state.percent = percent;
      addNumber(state.values, value);
      return state;
    },
    finalize: ({ values, percent }) => quantile(values, percent),
  });
}

function oneSelect(sql) {
  const start = sql.replace(/^(?:\s+|--[^\n]*(?:\n|$)|\/\*[\s\S]*?(?:\*\/|$))*/, "");
  if (!start) throw new QueryError("Enter a SQL query first.");
  if (sql.includes("\0") || !/^(?:SELECT|WITH)\b/i.test(start)) {
    throw new QueryError("Use one read-only query starting with SELECT or WITH.");
  }
  let source;
  // Have SQLite identify statement boundaries so comments and semicolons inside strings work normally.
  for (const statement of database.iterateStatements(sql)) {
    if (source !== undefined) throw new QueryError("Run one SQL query at a time.");
    source = statement.getSQL();
  }
  return source;
}

function queryRow(statement) {
  return statement.get(undefined, { useBigInt: true }).map(value => {
    if (typeof value !== "bigint") return value;
    const number = Number(value);
    return Number.isSafeInteger(number) ? number : value;
  });
}

function csvCell(value) {
  if (value === null) return "";
  let text = value instanceof Uint8Array
    ? "0x" + Array.from(value, byte => byte.toString(16).padStart(2, "0")).join("")
    : String(value);
  // Spreadsheet programs can interpret a text cell as a formula even when it is quoted.
  if (typeof value === "string" && /^(?:\s*[=+\-@]|[\t\r\n])/.test(text)) text = "'" + text;
  return /[",\r\n]/.test(text) ? `"${text.replaceAll('"', '""')}"` : text;
}

function csvRow(values) {
  return values.map(csvCell).join(",") + "\r\n";
}

function runQuery(sql, maxRows, withCsv) {
  const start = performance.now();
  const statement = database.prepare(oneSelect(sql));
  try {
    const columns = statement.getColumnNames();
    const rows = [];
    const chunks = [];
    let csv = withCsv ? "\ufeff" + csvRow(columns) : "";
    let rowCount = 0;
    while (statement.step()) {
      if (withCsv || rowCount < maxRows) {
        const row = queryRow(statement);
        if (rowCount < maxRows) rows.push(row);
        if (withCsv) {
          csv += csvRow(row);
          if (csv.length >= 65536) {
            chunks.push(csv);
            csv = "";
          }
        }
      }
      rowCount += 1;
    }
    const file = withCsv ? new Blob([...chunks, csv], { type: "text/csv;charset=utf-8" }) : null;
    return { columns, rows, rowCount, file, elapsedMs: performance.now() - start };
  } finally {
    statement.free();
  }
}

function queryMessage(error) {
  if (error instanceof QueryError) return error.message;
  const message = error.message || "";
  const column = /no such column: (.+)/i.exec(message);
  if (column) return `There is no column called ${column[1]}. See the list of columns below.`;
  const table = /no such table: (.+)/i.exec(message);
  if (table) return `There is no table called ${table[1]}. See the list of tables below.`;
  if (error.code?.startsWith("SQLITE_READONLY") || /readonly|read-only/i.test(message)) {
    return "This database is read-only. Use a SELECT query to read the figures.";
  }
  if (/^Median and percentile need|^The percentile must|^Use the same percentile/.test(message)) return message;
  const syntax = /^near (.+): syntax error$/i.exec(message);
  if (syntax) return `Check the SQL near ${syntax[1]}.`;
  if (/incomplete input/i.test(message)) return "This query looks unfinished. Check the quotes and brackets.";
  return "This query couldn’t run. Check the SQL and try again.";
}

self.onmessage = async ({ data: { id, action, config, sql, maxRows, withCsv, figures = [] } }) => {
  try {
    if (action === "load") {
      self.postMessage({ id, result: await openDatabase(config) });
    } else if (action === "query") {
      if (figures.length) await Promise.all(figures.map(loadFigure));
      self.postMessage({ id, running: true });
      self.postMessage({ id, result: runQuery(sql, maxRows, withCsv) });
    }
  } catch (error) {
    const message = action === "load" && !(error instanceof QueryError)
      ? "The ranking data couldn’t load. Try again or use the individual figure pages."
      : queryMessage(error);
    self.postMessage({ id, error: message });
  }
};
