const TABLES = {
  colleges: "One row per college, with its location and other names it filed under.",
  college_groups: "Group memberships for colleges, such as IIT or IIM.",
  filings: "One row per filing, with its edition, category, NIRF rank and source links.",
  filing_programmes: "The placement programmes reported in each filing.",
  figures: "Figure names, labels, units, and how each figure is worked out.",
  figure_values: "Values by filing and period. Filter by is_latest = 1 for the headline value.",
  latest: "One row per filing, with a column for each headline figure.",
  one_per_college: "One row per college and edition, with each figure taken from the widest filing that reports it.",
  one_per_college_figures: "The value, period, and source filing selected for each college, edition, and figure.",
};

function node(tag, text, className) {
  const element = document.createElement(tag);
  if (text !== undefined) element.textContent = text;
  if (className) element.className = className;
  return element;
}

function exampleQueries(year) {
  return [
    ["Library spending by filing in Maharashtra", `SELECT college, state, library_spend
FROM latest
WHERE state = 'Maharashtra' AND ranking_year = ${year}
  AND library_spend IS NOT NULL
ORDER BY library_spend DESC;`],
    ["Library spending with one row per college", `SELECT college, library_spend
FROM one_per_college
WHERE state = 'Maharashtra' AND ranking_year = ${year}
  AND library_spend IS NOT NULL
ORDER BY library_spend DESC;`],
    ["Library spending of IIT Bombay, every year", `WITH reported AS (
  SELECT v.period, v.value AS library_spend, f.ranking_year, f.filing_url, f.pdf_url,
         row_number() OVER (PARTITION BY v.period ORDER BY f.ranking_year DESC) AS choice
  FROM figure_values AS v JOIN filings AS f USING (filing_id)
  WHERE f.college_id = 'U-0306' AND f.category = 'Overall'
    AND v.figure = 'library_spend'
)
SELECT period, library_spend, ranking_year, filing_url, pdf_url
FROM reported WHERE choice = 1 ORDER BY period;`],
    ["Median students per teacher by state", `SELECT c.state, count(*) AS colleges,
       round(median(v.value), 1) AS median_students_per_teacher
FROM one_per_college_figures AS v JOIN colleges AS c USING (college_id)
WHERE v.figure = 'students_per_faculty' AND v.ranking_year = ${year}
  AND c.state <> ''
GROUP BY c.state ORDER BY c.state;`],
    ["Median salaries of four-year IIT graduates", `SELECT college, median_salary_ug4
FROM latest JOIN college_groups USING (college_id)
WHERE grp = 'IIT' AND category = 'Engineering' AND ranking_year = ${year}
  AND median_salary_ug4 IS NOT NULL
ORDER BY median_salary_ug4 DESC;`],
    ["Find the filing and PDF behind each figure", `SELECT c.name AS college, v.value AS library_spend, v.period,
       v.category, v.ranking_year, v.filing_url, v.pdf_url
FROM one_per_college_figures AS v JOIN colleges AS c USING (college_id)
WHERE v.figure = 'library_spend' AND v.ranking_year = ${year}
  AND c.state = 'Maharashtra'
ORDER BY v.value DESC;`],
  ];
}

function displayValue(value) {
  if (value === null) return "–";
  if (value instanceof Uint8Array) return "0x" + Array.from(value, byte => byte.toString(16).padStart(2, "0")).join("");
  return String(value);
}

export function setupSqlEditor({ byId, figures, year, readTables, run }) {
  const panel = byId("sql-panel"), input = byId("sql-input"), toggle = byId("sql-toggle");
  const resultSection = byId("sql-results"), message = byId("sql-message"), schema = byId("sql-schema");
  let tablesLoaded = false;

  function open(show, focus = false) {
    panel.hidden = !show;
    toggle.textContent = show ? "Hide the SQL" : "Show the SQL";
    toggle.setAttribute("aria-expanded", String(show));
    if (show && focus) input.focus();
  }

  function search() {
    const terms = byId("figure-search").value.toLowerCase().trim().split(/\s+/).filter(Boolean);
    const matches = figures.filter(figure => {
      const haystack = `${figure.figure} ${figure.label} ${figure.formula}`.toLowerCase();
      return terms.every(term => haystack.includes(term));
    });
    byId("sql-figures").replaceChildren(...matches.map(figure => {
      const item = node("li");
      item.append(node("code", figure.figure), node("strong", figure.label), node("span", figure.formula));
      return item;
    }));
    if (!matches.length) byId("sql-figures").append(node("li", "No figures match that search."));
  }

  async function showTables() {
    if (!schema.open || tablesLoaded) return;
    const list = byId("sql-tables");
    list.replaceChildren(node("dd", "Reading table columns…"));
    try {
      const columns = await readTables(Object.keys(TABLES));
      const byTable = new Map(Object.keys(TABLES).map(table => [table, []]));
      for (const { table_name, column_name } of columns) byTable.get(table_name).push(column_name);
      list.replaceChildren(...Object.entries(TABLES).flatMap(([table, description]) => {
        const title = node("dt");
        title.append(node("code", table));
        const detail = node("dd");
        detail.append(node("span", description), node("code", byTable.get(table).join(", "), "rank-schema-columns"));
        return [title, detail];
      }));
      tablesLoaded = true;
    } catch {
      list.replaceChildren(node("dd", "The table columns couldn’t load. Close this list and open it to try again."));
    }
  }

  toggle.addEventListener("click", () => open(panel.hidden, true));
  schema.addEventListener("toggle", showTables);
  byId("figure-search").addEventListener("input", search);
  byId("sql-form").addEventListener("submit", event => { event.preventDefault(); run(input.value); });
  for (const [label, sql] of exampleQueries(year)) {
    const item = node("li");
    const button = node("button", label);
    button.type = "button";
    button.addEventListener("click", () => {
      input.value = sql;
      message.textContent = "Example loaded. Run the query to see its results.";
      input.focus();
    });
    item.append(button);
    byId("sql-examples").append(item);
  }
  search();

  return {
    open,
    query(sql) { input.value = sql; },
    message(text) { message.textContent = text; },
    clear() { resultSection.hidden = true; message.textContent = ""; },
    render({ columns, rows, rowCount }) {
      const header = node("tr");
      for (const title of columns) {
        const cell = node("th", title);
        cell.scope = "col";
        header.append(cell);
      }
      byId("sql-head").replaceChildren(header);
      byId("sql-rows").replaceChildren(...rows.map(row => {
        const line = node("tr");
        row.forEach((value, index) => {
          const cell = node("td");
          const source = ["filing_url", "page_url", "pdf_url"].includes(columns[index]);
          if (source && typeof value === "string" && /^\/college\/|^https?:\/\//i.test(value)) {
            const anchor = node("a", value);
            anchor.href = value;
            cell.append(anchor);
          } else {
            cell.textContent = displayValue(value);
          }
          line.append(cell);
        });
        return line;
      }));
      const count = new Intl.NumberFormat("en-IN");
      byId("sql-result-count").textContent = rowCount > rows.length
        ? `Showing ${count.format(rows.length)} of ${count.format(rowCount)} rows. The CSV includes all rows.`
        : `${count.format(rowCount)} ${rowCount === 1 ? "row" : "rows"}`;
      byId("sql-table-frame").hidden = !rows.length;
      resultSection.hidden = false;
    },
  };
}
