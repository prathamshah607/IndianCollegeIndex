const QUERY_TIMEOUT_MS = 8000;
export const SCREEN_ROW_LIMIT = 1000;

export class RankUnavailableError extends Error {}

export class RankDatabase {
  #config;
  #timeoutMs;
  #onCrash;
  #worker;
  #ready;
  #nextId = 0;
  #requests = new Map();

  constructor(config, { timeoutMs = QUERY_TIMEOUT_MS, onCrash } = {}) {
    this.#config = config;
    this.#timeoutMs = timeoutMs;
    this.#onCrash = onCrash;
  }

  load() {
    if (this.#ready) return this.#ready;
    let worker;
    try {
      worker = new Worker(this.#config.workerUrl);
    } catch {
      return Promise.reject(new RankUnavailableError("This browser couldn’t start the ranking tool."));
    }
    this.#worker = worker;
    worker.addEventListener("message", event => {
      if (worker === this.#worker) this.#receive(event.data);
    });
    const onFailure = () => {
      if (worker !== this.#worker) return;
      const error = new RankUnavailableError("The ranking tool stopped while running in this browser.");
      this.#stop(error);
      this.#onCrash?.(error);
    };
    worker.addEventListener("error", onFailure);
    worker.addEventListener("messageerror", onFailure);
    this.#ready = this.#send({ action: "load", config: this.#config }).catch(error => {
      if (worker === this.#worker) this.#stop(error);
      throw new RankUnavailableError(error.message);
    });
    return this.#ready;
  }

  async query(sql, { maxRows = SCREEN_ROW_LIMIT, withCsv = false } = {}) {
    await this.load();
    return this.#send({ action: "query", sql, maxRows, withCsv });
  }

  close() {
    this.#stop(new Error("The ranking tool was closed."));
  }

  #send(message) {
    return new Promise((resolve, reject) => {
      if (!this.#worker) {
        reject(new Error("The ranking tool was closed."));
        return;
      }
      const id = this.#nextId++;
      this.#requests.set(id, { resolve, reject });
      try {
        this.#worker.postMessage({ id, ...message });
      } catch (error) {
        this.#requests.delete(id);
        reject(error);
      }
    });
  }

  #receive({ id, running, result, error }) {
    const request = this.#requests.get(id);
    if (!request) return;
    if (running) {
      request.timer = setTimeout(() => {
        this.#stop(new Error("This query took too long. Try narrowing it."));
        this.load().catch(error => this.#onCrash?.(error));
      }, this.#timeoutMs);
      return;
    }
    clearTimeout(request.timer);
    this.#requests.delete(id);
    if (error) request.reject(new Error(error));
    else request.resolve(result);
  }

  #stop(error) {
    this.#worker?.terminate();
    this.#worker = undefined;
    this.#ready = undefined;
    for (const request of this.#requests.values()) {
      clearTimeout(request.timer);
      request.reject(error);
    }
    this.#requests.clear();
  }
}

export function namedRows({ columns, rows }) {
  return rows.map(row => Object.fromEntries(columns.map((column, index) => [column, row[index]])));
}

export function readRankLink(search) {
  const params = new URLSearchParams(search);
  const list = key => [...new Set((params.get(key) || "").split(",").filter(Boolean))];
  return {
    sql: params.get("sql"), collegeSlugs: list("c"), groupChips: list("g"), extras: list("cols").slice(0, 3),
    category: params.get("cat"), year: params.get("year"), state: params.get("state"), family: params.get("by"),
    programme: params.get("prog"), order: params.get("order"), group: params.get("group"),
    management: params.get("run"), name: params.get("name"), sortBy: params.get("sort"), sortOrder: params.get("dir"),
  };
}

export function rankLink(state) {
  const params = new URLSearchParams();
  const fields = state.sql === undefined ? {
    c: state.collegeSlugs?.join(","), g: state.groupChips?.join(","), cat: state.category,
    year: state.year, state: state.state, by: state.family, prog: state.programme,
    order: state.order, cols: state.extras?.join(","), group: state.group, run: state.management,
    name: state.name, sort: state.sortBy, dir: state.sortOrder,
  } : { sql: state.sql };
  for (const [key, value] of Object.entries(fields)) if (value) params.set(key, value);
  const search = params.toString();
  return search ? `?${search}` : "";
}

export function tableColumnsQuery(tables) {
  return `SELECT s.name AS table_name, c.name AS column_name
FROM sqlite_schema AS s JOIN pragma_table_info(s.name) AS c
WHERE s.name IN (${tables.map(literal).join(", ")})
ORDER BY s.name, c.cid;`;
}

export async function readCatalogue(db) {
  const queries = {
    colleges: `SELECT college_id, slug, name, city, state, management, page_url, other_names
               FROM colleges ORDER BY name COLLATE NOCASE, city, college_id`,
    groups: "SELECT college_id, grp FROM college_groups ORDER BY grp, college_id",
    figures: "SELECT * FROM figures ORDER BY group_name, label, figure",
    categories: `SELECT category, category_name FROM filings GROUP BY category, category_name
                 ORDER BY min(scope_order)`,
    years: "SELECT DISTINCT ranking_year FROM filings ORDER BY ranking_year DESC",
  };
  const tables = await Promise.all(Object.entries(queries).map(async ([name, sql]) => {
    const result = await db.query(sql, { maxRows: Infinity });
    return [name, namedRows(result)];
  }));
  return Object.fromEntries(tables);
}

function literal(value) {
  return `'${String(value).replaceAll("'", "''")}'`;
}

function identifier(value) {
  if (typeof value !== "string" || !/^[a-z][a-z0-9_]*$/.test(value)) {
    throw new Error("Choose a figure from the list.");
  }
  return `"${value}"`;
}

function selection({ collegeIds = [], group, state, management, name, category, year }) {
  const collegeFilters = [];
  if (collegeIds.length) collegeFilters.push(`c.college_id IN (${collegeIds.map(literal).join(", ")})`);
  if (state) collegeFilters.push(`c.state = ${literal(state)}`);
  if (group) collegeFilters.push(`c.college_id IN (SELECT college_id FROM college_groups WHERE grp = ${literal(group)})`);
  if (management === "government") {
    collegeFilters.push("c.management IN ('Central Government', 'State Government', 'Local Body')");
  } else if (management === "private") {
    collegeFilters.push("c.management LIKE 'Private %'");
  }
  if (name) collegeFilters.push(`instr(lower(c.name || ' ' || c.other_names), lower(${literal(name)})) > 0`);

  const filingFilters = [];
  if (category) filingFilters.push(`f.category = ${literal(category)}`);
  if (year !== "recent") {
    const edition = year ? literal(year) : "(SELECT max(ranking_year) FROM filings)";
    filingFilters.push(`f.ranking_year = ${edition}`);
  }
  const latestByCollege = year === "recent" ? `,
editions AS (
  SELECT college_id, max(ranking_year) AS ranking_year
  FROM matching_filings
  GROUP BY college_id
),
eligible_filings AS (
  SELECT f.* FROM matching_filings AS f JOIN editions USING (college_id, ranking_year)
)` : ",\neligible_filings AS (SELECT * FROM matching_filings)";
  return `WITH selected_colleges AS (
  SELECT c.* FROM colleges AS c${where(collegeFilters)}
),
matching_filings AS (
  SELECT f.* FROM filings AS f JOIN selected_colleges USING (college_id)${where(filingFilters)}
)${latestByCollege}`;
}

function where(conditions) {
  return conditions.length ? `\n  WHERE ${conditions.join("\n    AND ")}` : "";
}

function reportedFigure(figure) {
  return `v.figure = ${literal(figure)} AND v.is_latest = 1 AND typeof(v.value) IN ('integer', 'real')`;
}

export function programmeQuery(filters) {
  return `${selection(filters)}
SELECT p.programme, count(DISTINCT f.college_id) AS colleges
FROM eligible_filings AS f JOIN filing_programmes AS p USING (filing_id)
GROUP BY p.programme
ORDER BY colleges DESC, p.programme;`;
}

export function rankQueries(filters) {
  const { figure, extras = [], order, sortBy, sortOrder } = filters;
  const main = identifier(figure);
  const extraFigures = [...new Set(extras)].filter(extra => extra !== figure).slice(0, 3);
  const extraColumns = extraFigures.map(extra => `l.${identifier(extra)}`);
  const direction = order === "low" ? "ASC" : "DESC";
  const displayColumns = ["position", "college", "period", "category", "ranking_year", figure, ...extraFigures];
  const sort = displayColumns.includes(sortBy) && sortBy !== "position"
    ? `${identifier(sortBy)} ${sortOrder === "low" ? "ASC" : "DESC"} NULLS LAST, ` : "";
  const eligible = selection(filters);
  const reported = reportedFigure(figure);
  const results = `${eligible},
reported AS (
  SELECT f.*, v.value, v.period, v.detail,
         row_number() OVER (PARTITION BY f.college_id ORDER BY f.scope_order, f.filing_id) AS filing_choice
  FROM eligible_filings AS f JOIN figure_values AS v USING (filing_id)
  WHERE ${reported}
),
ranked AS (
  SELECT *, rank() OVER (ORDER BY value ${direction}) AS position
  FROM reported WHERE filing_choice = 1
)
SELECT r.position, c.name AS college, r.value AS ${main}${extraColumns.length ? `, ${extraColumns.join(", ")}` : ""},
       r.period, r.category, r.category_name, r.ranking_year, r.detail, r.filing_id, r.filing_url, r.pdf_url,
       c.college_id, c.slug, c.city, c.state, c.page_url
FROM ranked AS r JOIN selected_colleges AS c USING (college_id)${extraColumns.length ? "\nJOIN latest AS l USING (filing_id)" : ""}
ORDER BY ${sort}position, college COLLATE NOCASE, c.college_id;`;
  const missing = `${eligible},
having_filed AS (SELECT DISTINCT college_id FROM eligible_filings),
having_reported AS (
  SELECT DISTINCT f.college_id
  FROM eligible_filings AS f JOIN figure_values AS v USING (filing_id)
  WHERE ${reported}
)
SELECT c.college_id, c.slug, c.name, c.city, c.state, c.page_url,
       CASE WHEN f.college_id IS NULL THEN 'no_filing' ELSE 'no_figure' END AS reason
FROM selected_colleges AS c
LEFT JOIN having_filed AS f USING (college_id)
LEFT JOIN having_reported AS r USING (college_id)
WHERE r.college_id IS NULL
ORDER BY c.name COLLATE NOCASE, c.college_id;`;
  return { results, missing };
}
