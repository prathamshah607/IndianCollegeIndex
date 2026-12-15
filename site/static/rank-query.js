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

export const MAX_FIGURES = 5;
export const METHODS = ["average", "first", "top"];
export const TOP_SIZES = ["10", "25", "50", "100"];

// A link keeps the whole question: figures as "key:order" pairs, how to combine them, and the colleges.
export function readRankLink(search) {
  const params = new URLSearchParams(search);
  const list = key => [...new Set((params.get(key) || "").split(",").filter(Boolean))];
  const figures = list("f").slice(0, MAX_FIGURES).map(pair => {
    const [figure, order] = pair.split(":");
    return { figure, order: order === "low" ? "low" : order === "high" ? "high" : "" };
  });
  const method = params.get("how");
  return {
    sql: params.get("sql"), collegeSlugs: list("c"), groupChips: list("g"), figures,
    method: METHODS.includes(method) ? method : "average",
    top: TOP_SIZES.includes(params.get("top")) ? params.get("top") : "25",
    category: params.get("cat"), year: params.get("year"), state: params.get("state"),
    management: params.get("run"),
  };
}

export function rankLink(state) {
  const params = new URLSearchParams();
  const fields = state.sql === undefined ? {
    f: state.figures?.map(entry => `${entry.figure}:${entry.order}`).join(","),
    how: state.figures?.length > 1 && state.method !== "average" ? state.method : "",
    top: state.method === "top" ? state.top : "",
    c: state.collegeSlugs?.join(","), g: state.groupChips?.join(","), cat: state.category,
    year: state.year, state: state.state, run: state.management,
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

// Every figure is read on its own: each college's value comes from the widest filing that reports it.
// Positions are worked out among the colleges that reported every figure, so they can be compared.
export function rankQueries(filters) {
  const { method = "average", top = "25" } = filters;
  const seen = new Set();
  const figures = (filters.figures || []).filter(entry => !seen.has(entry.figure) && seen.add(entry.figure))
    .slice(0, MAX_FIGURES).map(entry => ({ key: entry.figure, name: identifier(entry.figure),
                                            direction: entry.order === "low" ? "ASC" : "DESC" }));
  if (!figures.length) throw new Error("Choose a figure to rank by.");
  const eligible = selection(filters);
  const reported = i => `v.figure = ${literal(figures[i].key)} AND v.is_latest = 1 AND typeof(v.value) IN ('integer', 'real')`;
  const n = figures.length, each = fn => figures.map((_, i) => fn(i + 1, i));

  const values = each((k, i) => `v${k} AS (
  SELECT college_id, value, period, category_name, ranking_year, filing_url, pdf_url FROM (
    SELECT f.college_id, v.value, v.period, f.category_name, f.ranking_year, f.filing_url, f.pdf_url,
           row_number() OVER (PARTITION BY f.college_id ORDER BY f.scope_order, f.filing_id) AS pick
    FROM eligible_filings AS f JOIN figure_values AS v USING (filing_id)
    WHERE ${reported(i)}
  ) WHERE pick = 1
)`).join(",\n");
  const joined = `SELECT v1.college_id, ${each(k => ["value", "period", "category_name", "ranking_year", "filing_url", "pdf_url"]
    .map(column => `v${k}.${column} AS ${column}_${k}`).join(", ")).join(",\n       ")}
  FROM v1${each(k => k > 1 ? `\n  JOIN v${k} USING (college_id)` : "").join("")}`;
  const positions = each((k, i) => `rank() OVER (ORDER BY value_${k} ${figures[i].direction}) AS position_${k}`).join(",\n         ");
  const average = n > 1 ? `(${each(k => `position_${k}`).join(" + ")}) * 1.0 / ${n}` : "position_1";
  const kept = method === "top" && n > 1 ? `\nWHERE ${each(k => `position_${k} <= ${Number(top)}`).join(" AND ")}` : "";
  const orderKey = method === "first" || n === 1 ? "position_1" : "average_position";
  const columns = each((k, i) => `r.value_${k} AS ${figures[i].name}, r.position_${k} AS "${figures[i].key}_position",
       r.period_${k} AS "${figures[i].key}_period", r.category_name_${k} || ' ' || r.ranking_year_${k} AS "${figures[i].key}_filing",
       r.filing_url_${k} AS "${figures[i].key}_filing_url", r.pdf_url_${k} AS "${figures[i].key}_pdf_url"`).join(",\n       ");

  const results = `${eligible},
${values},
joined AS (
  ${joined}
),
positioned AS (
  SELECT *,
         ${positions}
  FROM joined
),
scored AS (
  SELECT *, ${average} AS average_position FROM positioned${kept}
),
ranked AS (
  SELECT *, rank() OVER (ORDER BY ${orderKey}) AS position FROM scored
)
SELECT r.position, c.name AS college, ${n > 1 ? "round(r.average_position, 1) AS average_position,\n       " : ""}${columns},
       c.college_id, c.slug, c.city, c.state, c.page_url
FROM ranked AS r JOIN selected_colleges AS c USING (college_id)
ORDER BY r.position, r.average_position, college COLLATE NOCASE, c.college_id;`;

  const have = each((k, i) => `having_${k} AS (
  SELECT DISTINCT f.college_id
  FROM eligible_filings AS f JOIN figure_values AS v USING (filing_id)
  WHERE ${reported(i)}
)`).join(",\n");
  const missing = `${eligible},
having_filed AS (SELECT DISTINCT college_id FROM eligible_filings),
${have}
SELECT * FROM (
  SELECT c.college_id, c.slug, c.name, c.city, c.state, c.page_url,
         f.college_id IS NOT NULL AS filed${each(k => `, h${k}.college_id IS NOT NULL AS has_${k}`).join("")}
  FROM selected_colleges AS c
  LEFT JOIN having_filed AS f USING (college_id)${each(k => `\n  LEFT JOIN having_${k} AS h${k} USING (college_id)`).join("")}
)
WHERE NOT (${each(k => `has_${k}`).join(" AND ")})
ORDER BY name COLLATE NOCASE, college_id;`;
  return { results, missing };
}
