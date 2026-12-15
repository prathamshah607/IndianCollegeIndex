(function () {
  "use strict";
  let MAX_FIGURES = 5;

  const app = document.getElementById("rank-app");
  const byId = id => document.getElementById(`rank-${id}`);
  const form = byId("form");
  const controls = form.elements;
  const number = new Intl.NumberFormat("en-IN");
  const groupOrder = ["Placements", "Students", "Teachers", "Spending", "Research", "Hospital", "Innovation", "Sustainability", "NIRF rank"];
  const presets = [
    { label: "Library spending in Maharashtra", figures: ["library_spend"], state: "Maharashtra" },
    { label: "IIT salary and students per teacher", figures: ["median_salary_ug4", "students_per_faculty:low"],
      category: "Engineering", group: "IIT" },
    { label: "Engineering salary, teachers and research money", category: "Engineering",
      figures: ["median_salary_ug4", "students_per_faculty:low", "research_per_teacher"] },
    { label: "Medical: hospital beds and students per teacher", figures: ["hospital_beds", "students_per_faculty:low"],
      category: "Medical" },
    { label: "IIM students per teacher", figures: ["students_per_faculty:low"], category: "Management", group: "IIM" },
    { label: "B.Tech salary at four colleges", figures: ["median_salary_ug4"], category: "Engineering",
      colleges: ["U-0490", "C-7252", "U-0473", "C-33777"] },
  ];

  function element(tag, text, className) {
    const node = document.createElement(tag);
    if (text !== undefined) node.textContent = text;
    if (className) node.className = className;
    return node;
  }

  function link(text, url) {
    if (!/^\/college\/|^https?:\/\//i.test(url || "")) return element("span", text);
    const anchor = element("a", text);
    anchor.href = url;
    return anchor;
  }

  function updateStatus(message, failed = false) {
    byId("message").textContent = message;
    byId("status").hidden = !message;
    byId("status").classList.toggle("rank-failed", failed);
    byId("recovery").hidden = !failed;
    if (failed) byId("workspace").hidden = true;
  }

  function familyKey(figure) {
    return figure.programme ? figure.figure.slice(0, -(figure.programme.length + 1)) : figure.figure;
  }

  function programmeLabel(key) {
    const [, kind, years] = /^(ug|pgi|pg)(\d*)$/.exec(key);
    const level = { ug: "undergraduate", pg: "postgraduate", pgi: "integrated postgraduate" }[kind];
    return years ? `${years}-year ${level}` : level;
  }

  function programmeOrder(left, right) {
    const [, first, years1] = /^(ug|pgi|pg)(\d*)$/.exec(left);
    const [, second, years2] = /^(ug|pgi|pg)(\d*)$/.exec(right);
    const types = ["ug", "pgi", "pg"];
    return types.indexOf(first) - types.indexOf(second) || Number(years1) - Number(years2);
  }

  function groupedOptions(select, entries) {
    for (const name of groupOrder) {
      const group = document.createElement("optgroup");
      group.label = name;
      for (const entry of entries) {
        if (entry.group === name) group.append(new Option(entry.label, entry.key));
      }
      if (group.children.length) select.append(group);
    }
  }

  function setOptions(select, placeholder, options) {
    select.replaceChildren(new Option(placeholder, ""), ...options.map(([value, label]) => new Option(label, value)));
  }

  function collegePicker(catalogue, onChange) {
    const input = byId("picker"), list = byId("suggestions"), chips = byId("chips"), status = byId("picker-status");
    const colleges = catalogue.colleges.map(college => {
      const entry = { key: `c:${college.college_id}`, ids: [college.college_id], slug: college.slug, label: college.name,
                      location: [college.city, college.state].filter(Boolean).join(", ") };
      entry.search = CollegeSearch.prepare([college.name, ...college.other_names.split(" | ")], college.city || "");
      entry.search.entry = entry;
      return entry;
    });
    const groups = new Map();
    for (const { college_id, grp } of catalogue.groups) {
      if (!groups.has(grp)) groups.set(grp, { key: `g:${grp}`, group: grp, ids: [], label: `All ${grp}${grp.endsWith("S") ? "" : "s"}` });
      groups.get(grp).ids.push(college_id);
    }
    const entries = new Map([...colleges, ...groups.values()].map(entry => [entry.key, entry]));
    const bySlug = new Map(colleges.map(entry => [entry.slug, entry.key]));
    const selected = new Map();
    let suggestions = [], active = -1;

    function close() {
      list.hidden = true;
      input.setAttribute("aria-expanded", "false");
      input.removeAttribute("aria-activedescendant");
      active = -1;
    }

    function renderChips() {
      const ordered = [...selected.values()].sort((left, right) => Number(!!right.group) - Number(!!left.group));
      chips.replaceChildren(...ordered.map(entry => {
        const chip = element("li");
        const label = element("span", entry.label);
        const remove = element("button", "Remove");
        remove.type = "button";
        remove.setAttribute("aria-label", `Remove ${entry.label}`);
        remove.addEventListener("click", () => {
          selected.delete(entry.key);
          renderChips();
          input.focus();
          onChange();
          status.textContent = `${entry.label} removed.`;
        });
        chip.append(label, remove);
        return chip;
      }));
      chips.hidden = !selected.size;
    }

    function add(entry) {
      if (selected.size >= 50) {
        status.textContent = "You can choose up to 50 colleges or groups.";
        close();
        return;
      }
      selected.set(entry.key, entry);
      input.value = "";
      close();
      renderChips();
      onChange();
      status.textContent = `${entry.label} added.`;
    }

    function search() {
      const terms = CollegeSearch.words(input.value);
      if (!terms.length) {
        close();
        return;
      }
      const groupMatches = terms.length === 1 ? Array.from(groups.entries())
        .filter(([name, entry]) => name.toLowerCase().startsWith(terms[0]) && !selected.has(entry.key))
        .map(([, entry]) => entry) : [];
      const matched = CollegeSearch.search(colleges.map(entry => entry.search), input.value,
        { filter: found => !selected.has(found.entry.key) }).items.map(found => found.entry);
      suggestions = [...groupMatches, ...matched].slice(0, 10);
      list.replaceChildren(...suggestions.map((entry, index) => {
        const option = element("li");
        option.id = `rank-suggestion-${index}`;
        option.setAttribute("role", "option");
        option.setAttribute("aria-selected", "false");
        const label = entry.key.startsWith("g:") ? `${entry.label} (${number.format(entry.ids.length)})` : entry.label;
        option.append(element("span", label));
        if (entry.location) option.append(element("small", entry.location));
        option.addEventListener("mousedown", event => event.preventDefault());
        option.addEventListener("click", () => add(entry));
        return option;
      }));
      active = -1;
      list.hidden = !suggestions.length;
      input.removeAttribute("aria-activedescendant");
      input.setAttribute("aria-expanded", String(!list.hidden));
      status.textContent = suggestions.length ? "" : "No college or group matches that name.";
    }

    input.addEventListener("input", search);
    input.addEventListener("focus", search);
    input.addEventListener("blur", close);
    input.addEventListener("keydown", event => {
      if (event.key === "Escape") close();
      if (event.key === "Enter" && !list.hidden) {
        event.preventDefault();
        add(suggestions[Math.max(active, 0)]);
      }
      if (event.key !== "ArrowDown" && event.key !== "ArrowUp") return;
      if (list.hidden) search();
      if (list.hidden) return;
      event.preventDefault();
      if (active >= 0) list.children[active].setAttribute("aria-selected", "false");
      const shift = event.key === "ArrowDown" ? 1 : -1;
      active = active < 0 && shift < 0 ? suggestions.length - 1 : (active + shift + suggestions.length) % suggestions.length;
      const option = list.children[active];
      option.setAttribute("aria-selected", "true");
      input.setAttribute("aria-activedescendant", option.id);
      option.scrollIntoView({ block: "nearest" });
    });

    function select(keys) {
      selected.clear();
      for (const key of keys) {
        if (selected.size >= 50) break;
        if (entries.has(key)) selected.set(key, entries.get(key));
      }
      renderChips();
      input.value = "";
      status.textContent = "";
      close();
    }

    return {
      groups,
      select,
      restore: (slugs, groups) => select([...groups.map(group => `g:${group}`), ...slugs.map(slug => bySlug.get(slug))]),
      selection() {
        const chips = [...selected.values()];
        return { collegeIds: [...new Set(chips.flatMap(entry => entry.ids))],
                 collegeSlugs: chips.map(entry => entry.slug).filter(Boolean),
                 groupChips: chips.map(entry => entry.group).filter(Boolean) };
      },
    };
  }

  // Figures the filings give both as a count and as a percentage. Each pair becomes one figure with a "Show as" choice.
  // [count figure, percentage figure], without the programme suffix.
  const PAIRS = [["graduated", "ontime"], ["placed_count", "placed"], ["higher_studies_count", "higher_studies"],
                 ["admitted", "seats"], ["waste_recycled_kg", "waste_recycled"], ["energy_generated", "energy_made_on_campus"]];

  const orderLabel = order => (order === "low" ? "Lowest first" : "Highest first");

  // One row per figure: the figure, its programme when it has one, and which end to start from.
  function figureRows(families, figures) {
    const box = byId("figures"), add = byId("add-figure");
    const rows = [];
    const options = [...families.values()];
    let onChange = () => {};

    function resolved(row) {
      const family = families.get(row.family.value);
      const source = row.show.value === "number" && family.counts ? family.counts : family.options;
      return source.get(row.programme.value) || source.get("");
    }

    function fillProgrammes(row, preferred = "") {
      const family = families.get(row.family.value);
      const keys = [...family.options.keys()].filter(Boolean).sort(programmeOrder);
      row.programmeField.hidden = !keys.length;
      row.showField.hidden = !family.counts;
      if (!family.counts) row.show.value = "percent";
      row.programme.replaceChildren(...keys.map(key => new Option(programmeLabel(key), key)));
      row.manual = keys.includes(preferred);
      if (row.manual) row.programme.value = preferred;
      row.order.value = resolved(row).default_order;
    }

    function labelled(text, control) {
      const label = element("label", text);
      label.append(control);
      return label;
    }

    function renumber() {
      rows.forEach((row, index) => {
        row.family.setAttribute("aria-label", `Figure ${index + 1}`);
        row.remove.setAttribute("aria-label", `Remove figure ${index + 1}`);
        row.remove.hidden = rows.length === 1;
      });
      add.hidden = rows.length >= MAX_FIGURES;
      byId("method-field").hidden = rows.length < 2;
    }

    function append(spec = { family: "students" }, focus = false) {
      if (rows.length >= MAX_FIGURES) return;
      const row = { manual: false };
      const wrap = element("div", undefined, "rank-figure");
      row.family = element("select");
      row.family.name = "figure";
      groupedOptions(row.family, options);
      row.programme = element("select");
      row.order = element("select");
      row.order.append(new Option("Highest first", "high"), new Option("Lowest first", "low"));
      row.remove = element("button", "Remove", "rank-link");
      row.remove.type = "button";
      row.show = element("select");
      row.show.append(new Option("Percentage", "percent"), new Option("Number", "number"));
      row.showField = labelled("Show as", row.show);
      row.programmeField = labelled("Programme", row.programme);
      row.programmeField.hidden = true;
      row.familyField = labelled("Figure", row.family);
      row.orderField = labelled("Start with", row.order);
      row.familyField.classList.add("rank-f-figure");
      row.programmeField.classList.add("rank-f-programme");
      row.showField.classList.add("rank-f-show");
      row.orderField.classList.add("rank-f-order");
      wrap.append(row.familyField, row.programmeField, row.showField, row.orderField, row.remove);
      row.el = wrap;
      row.family.value = families.has(spec.family) ? spec.family : "students";
      fillProgrammes(row, spec.programme || "");
      if (spec.show && !row.showField.hidden) row.show.value = spec.show;
      row.order.value = spec.order || resolved(row).default_order;
      row.family.addEventListener("change", () => { fillProgrammes(row); onChange(); });
      row.show.addEventListener("change", () => { row.order.value = resolved(row).default_order; });
      row.programme.addEventListener("change", () => { row.manual = true; });
      row.remove.addEventListener("click", () => {
        const index = rows.indexOf(row);
        rows.splice(index, 1);
        wrap.remove();
        renumber();
        (rows[Math.min(index, rows.length - 1)].family).focus();
      });
      rows.push(row);
      box.append(wrap);
      renumber();
      if (focus) row.family.focus();
    }

    add.addEventListener("click", () => append(undefined, true));
    return {
      onChange: fn => { onChange = fn; },
      set(list) {
        for (const row of rows) row.el.remove();
        rows.length = 0;
        for (const entry of list.length ? list : [{ family: "students" }]) append(entry);
      },
      // A figure with programmes starts on the programme most colleges in the selection reported.
      choose(reported) {
        for (const row of rows) {
          if (row.programmeField.hidden || row.manual) continue;
          const family = families.get(row.family.value);
          const match = reported.find(item => family.options.has(item.programme));
          if (match) row.programme.value = match.programme;
        }
      },
      needsProgrammes: () => rows.some(row => !row.programmeField.hidden && !row.manual),
      values: () => rows.map(row => ({ figure: resolved(row).figure, order: row.order.value })),
    };
  }

  const alias = new Map();   // count family -> the merged family it lives in

  function fromSpec(figures, text) {
    const [key, order] = text.split(":");
    const figure = figures.get(key);
    const family = familyKey(figure);
    const merged = alias.get(family);
    return { family: merged || family, programme: figure.programme || "", order: order || figure.default_order,
             show: merged ? "number" : "percent" };
  }

  async function start() {
    updateStatus("Loading ranking data…");
    const [query, sqlPage] = await Promise.all([import(app.dataset.queryUrl), import(app.dataset.sqlUrl)]);
    const { RankDatabase, RankUnavailableError, programmeQuery, rankQueries, namedRows, readCatalogue,
            readRankLink, rankLink, tableColumnsQuery } = query;
    MAX_FIGURES = query.MAX_FIGURES;
    const unavailable = error => updateStatus(error.message || "The ranking data couldn’t load.", true);
    const config = {
      workerUrl: app.dataset.workerUrl,
      loaderUrl: app.dataset.loaderUrl, wasmUrl: app.dataset.wasmUrl,
    };
    const db = new RankDatabase({ ...config, databaseUrl: app.dataset.databaseUrl }, { onCrash: unavailable });
    const sqlDb = new RankDatabase({ ...config, databaseUrl: app.dataset.queryDatabaseUrl });
    if (readRankLink(location.search).sql !== null) sqlDb.load().catch(() => {});
    const catalogue = await readCatalogue(db);
    const figures = new Map(catalogue.figures.map(figure => [figure.figure, figure]));
    const families = new Map();
    for (const figure of catalogue.figures) {
      if (figure.unit === "text") continue;
      const key = familyKey(figure);
      const label = figure.programme ? figure.label.slice(0, figure.label.lastIndexOf(", ")) : figure.label;
      if (!families.has(key)) families.set(key, { key, label, group: figure.group_name, options: new Map() });
      families.get(key).options.set(figure.programme || "", figure);
    }
    for (const [count, percent] of PAIRS) {
      const counts = families.get(count), merged = families.get(percent);
      if (!counts || !merged) continue;
      merged.counts = counts.options;
      alias.set(count, percent);
      families.delete(count);
    }
    const picker = collegePicker(catalogue, () => refreshProgrammes().catch(handleQueryError));
    const rows = figureRows(families, figures);
    const years = catalogue.years.map(row => row.ranking_year);
    setOptions(controls.category, "Any category", catalogue.categories.map(row => [row.category, row.category_name]));
    controls.year.replaceChildren(...years.map(year => new Option(`NIRF ${year}`, year)), new Option("Each college’s latest filing", "recent"));
    const states = [...new Set(catalogue.colleges.map(row => row.state).filter(Boolean))].sort();
    setOptions(controls.state, "All states", states.map(state => [state, state]));
    const editor = sqlPage.setupSqlEditor({
      byId, figures: catalogue.figures, year: years[0],
      readTables: async tables => namedRows(await sqlDb.query(tableColumnsQuery(tables), { maxRows: Infinity })),
      run: sql => showSql(sql),
    });

    let request = 0, programmeUpdate = 0, current, downloadUrl;

    function scope() {
      return { ...picker.selection(), state: controls.state.value, category: controls.category.value,
               year: controls.year.value, management: controls.management.value };
    }

    async function refreshProgrammes(colleges = scope()) {
      if (!rows.needsProgrammes()) return;
      const version = ++programmeUpdate;
      const reported = namedRows(await db.query(programmeQuery(colleges)));
      if (version === programmeUpdate) rows.choose(reported);
    }

    function handleQueryError(error) {
      if (error instanceof RankUnavailableError) unavailable(error);
      else byId("progress").textContent = error.message;
    }

    function publish(result, state, historyMode, fileName) {
      if (downloadUrl) URL.revokeObjectURL(downloadUrl);
      downloadUrl = URL.createObjectURL(result.file);
      const download = byId("csv");
      download.href = downloadUrl;
      download.download = fileName;
      download.hidden = false;
      const url = new URL(location.href);
      url.search = rankLink(state);
      url.hash = "";
      if (historyMode && url.search !== location.search) {
        if (historyMode === "replace") history.replaceState(null, "", url);
        else history.pushState(null, "", url);
      }
    }

    // ---- the table: position, college, then each figure with its value and the college's position on it ----

    function sortedRows() {
      const { rows: all, sortKey, sortDirection } = current;
      if (!sortKey) return all;
      const sign = sortDirection === "desc" ? -1 : 1;
      const value = row => row[sortKey];
      return [...all].sort((left, right) => {
        const a = value(left), b = value(right);
        if (a === b) return left.position - right.position;
        if (a === null || a === undefined) return 1;
        if (b === null || b === undefined) return -1;
        return (typeof a === "string" ? a.localeCompare(b) : a - b) * sign;
      });
    }

    function sortBy(key) {
      current.sortDirection = current.sortKey === key && current.sortDirection === "asc" ? "desc" : "asc";
      current.sortKey = key === "position" ? "" : key;
      if (key === "position") current.sortDirection = "asc";
      renderTable();
    }

    function renderTable() {
      const { figs, multi, averaged, sortKey, sortDirection } = current;
      const columns = [
        { key: "position", title: "Position", kind: "position" },
        { key: "college", title: "College", kind: "college" },
        ...(averaged ? [{ key: "average_position", title: "Average position", kind: "average" }] : []),
        ...figs.map(item => ({ key: `${item.figure.figure}_position`, title: item.figure.label, kind: "figure", item })),
      ];
      const header = element("tr");
      for (const column of columns) {
        const cell = element("th", undefined, `rank-col-${column.kind}`);
        cell.scope = "col";
        const active = column.key === (sortKey || "position");
        const button = element("button", column.title, "rank-sort");
        button.type = "button";
        button.addEventListener("click", () => sortBy(column.key));
        if (active) cell.setAttribute("aria-sort", sortDirection === "desc" ? "descending" : "ascending");
        cell.append(button);
        if (column.item) cell.append(element("small", orderLabel(column.item.order)));
        header.append(cell);
      }
      byId("head").replaceChildren(header);
      byId("rows").replaceChildren(...sortedRows().map(row => {
        const tr = element("tr");
        for (const column of columns) {
          const cell = element("td", undefined, `rank-col-${column.kind}`);
          cell.dataset.label = column.kind === "figure" ? column.title : "";
          if (column.kind === "position") {
            cell.textContent = row.position;
            cell.dataset.label = "Position";
          } else if (column.kind === "college") {
            const name = link(row.college, row.page_url);
            name.classList.add("rank-college-link");
            cell.append(name);
            const place = [row.city, row.state].filter(Boolean).join(", ");
            if (place) cell.append(element("small", place));
          } else if (column.kind === "average") {
            cell.textContent = row.average_position;
            cell.dataset.label = "Average position";
          } else {
            const { figure } = column.item, key = figure.figure;
            const value = element("strong", CollegeFormat.show(figure.unit, row[key]));
            cell.append(value);
            if (multi) cell.append(element("span", `Position ${row[`${key}_position`]}`, "rank-pos"));
            const source = element("small");
            source.append(`${row[`${key}_period`]} · `, link(row[`${key}_filing`], row[`${key}_filing_url`]));
            cell.append(source);
          }
          tr.append(cell);
        }
        return tr;
      }));
    }

    function describe(filters, figs, count) {
      const names = figs.map(item => item.figure.label);
      const n = figs.length;
      if (n === 1) {
        return `Ordered by ${names[0].toLowerCase()}, ${orderLabel(figs[0].order).toLowerCase()}.`;
      }
      const base = `${count} ${count === 1 ? "college" : "colleges"} reported all ${n} figures. Positions compare those colleges with each other. `;
      if (filters.method === "first") return `${base}They are in order of ${names[0].toLowerCase()}, ${orderLabel(figs[0].order).toLowerCase()}. The other figures are shown beside it.`;
      const average = "Each figure gives a college a position, where 1 is the first in the order you chose. Average position is the plain average of those positions.";
      if (filters.method === "top") return `${base}Only colleges in the first ${filters.top} positions on every figure are shown, ordered by average position. ${average}`;
      return `${base}${average}`;
    }

    function renderMissing(rowsMissing, figs) {
      byId("missing").hidden = !rowsMissing.length;
      byId("missing").open = false;
      const count = number.format(rowsMissing.length);
      byId("missing-title").textContent = figs.length === 1
        ? `${count} ${rowsMissing.length === 1 ? "college" : "colleges"} in this selection did not report this figure`
        : `${count} ${rowsMissing.length === 1 ? "college" : "colleges"} in this selection did not report every figure`;
      byId("missing-list").replaceChildren(...rowsMissing.map(row => {
        const item = element("li");
        const lacking = figs.filter((_, index) => !row[`has_${index + 1}`]).map(entry => entry.figure.label);
        item.append(link(row.name, row.page_url), element("span", row.filed
          ? `Did not report ${lacking.join("; ")}.` : "No filing for the chosen year and category."));
        return item;
      }));
    }

    function renderFormulas(figs) {
      byId("formulas").replaceChildren(...figs.flatMap(({ figure }) => {
        const term = element("dt", figure.label);
        const detail = element("dd", [figure.formula, figure.caution].filter(Boolean).join(" "));
        return [term, detail];
      }));
    }

    async function show(filters, { historyMode = "push" } = {}) {
      const id = ++request;
      byId("progress").textContent = "Ordering colleges…";
      try {
        if (!filters) {
          const colleges = scope();
          await refreshProgrammes(colleges);
          if (id !== request) return;
          filters = { ...colleges, figures: rows.values(), method: controls.method.value, top: controls.top.value };
        }
        const unique = [];
        for (const entry of filters.figures) if (!unique.some(other => other.figure === entry.figure)) unique.push(entry);
        filters = { ...filters, figures: unique };
        if (unique.length < 2) filters.method = "average";
        const queries = rankQueries(filters);
        const requiredFigures = unique.map(entry => entry.figure);
        const [results, missing] = await Promise.all([
          db.query(queries.results, { figures: requiredFigures, withCsv: true }),
          db.query(queries.missing, { figures: requiredFigures, maxRows: Infinity }),
        ]);
        if (id !== request) return;
        const figs = unique.map(entry => ({ ...entry, figure: figures.get(entry.figure) }));
        const count = number.format(results.rowCount);
        current = { rows: namedRows(results), figs, multi: figs.length > 1,
                    averaged: figs.length > 1 && filters.method !== "first", sortKey: "", sortDirection: "asc" };
        byId("results-title").textContent = results.rowCount
          ? `${count} ${results.rowCount === 1 ? "college" : "colleges"} ranked` : "No colleges to rank";
        byId("how").textContent = results.rowCount ? describe(filters, figs, count) : "";
        byId("how").hidden = !results.rowCount;
        byId("empty").hidden = !!results.rowCount;
        byId("empty").textContent = filters.method === "top" && unique.length > 1
          ? "No college is in the first " + filters.top + " positions on every figure. Try a larger number or fewer figures."
          : "No college reported every one of these figures. Remove a figure, or widen the year, category or state.";
        byId("table-frame").hidden = !results.rowCount;
        byId("row-limit").hidden = results.rowCount === current.rows.length;
        byId("row-limit").textContent = `Showing the first ${number.format(current.rows.length)} rows. The CSV file has all of them.`;
        renderTable();
        renderFormulas(figs);
        renderMissing(namedRows(missing), figs);
        editor.query(queries.results);
        editor.clear();
        byId("results").hidden = false;
        byId("progress").textContent = "";
        publish(results, filters, historyMode, "nirf-ranking.csv");
      } catch (error) {
        if (id === request) handleQueryError(error);
      }
    }

    async function showSql(sql, historyMode = "push") {
      const id = ++request;
      editor.message("Opening the SQL database…");
      byId("progress").textContent = "";
      try {
        await sqlDb.load();
        if (id !== request) return;
        editor.message("Running query…");
        const result = await sqlDb.query(sql, { withCsv: true });
        if (id !== request) return;
        editor.render(result);
        editor.message("");
        byId("results").hidden = true;
        publish(result, { sql }, historyMode, "nirf-query.csv");
      } catch (error) {
        if (id !== request) return;
        editor.message(error.message);
      }
    }

    function setControl(control, value, fallback = "") {
      const match = [...control.options].find(option => option.value.toLowerCase() === (value || "").toLowerCase());
      control.value = match ? match.value : fallback;
    }

    function setMethod(method, top) {
      controls.method.value = method;
      controls.top.value = top;
    }

    function restoreLink(historyMode) {
      const state = readRankLink(location.search);
      if (state.sql !== null) {
        editor.open(true);
        editor.query(state.sql);
        return showSql(state.sql, historyMode);
      }
      editor.open(false);
      rows.set(state.figures.filter(entry => figures.has(entry.figure))
        .map(entry => fromSpec(figures, `${entry.figure}:${entry.order}`)));
      picker.restore(state.collegeSlugs, state.groupChips);
      setControl(controls.category, state.category);
      setControl(controls.year, state.year, years[0]);
      setControl(controls.state, state.state);
      setControl(controls.management, state.management);
      setMethod(state.method, state.top);
      return show(undefined, { historyMode });
    }

    function applyPreset(preset) {
      picker.select(preset.group ? [`g:${preset.group}`] : (preset.colleges || []).map(id => `c:${id}`));
      controls.category.value = preset.category || "";
      controls.state.value = preset.state || "";
      controls.year.value = years[0];
      controls.management.value = "";
      setMethod("average", "25");
      rows.set(preset.figures.map(text => fromSpec(figures, text)));
      show();
    }

    for (const preset of presets) {
      if (!preset.figures.every(text => figures.has(text.split(":")[0]))) continue;
      const item = element("li");
      const button = element("button", preset.label);
      button.type = "button";
      button.addEventListener("click", () => applyPreset(preset));
      item.append(button);
      byId("presets").append(item);
    }
    rows.onChange(() => refreshProgrammes().catch(handleQueryError));
    for (const name of ["year", "category", "state", "management"]) {
      controls[name].addEventListener("change", () => refreshProgrammes().catch(handleQueryError));
    }
    form.addEventListener("submit", event => { event.preventDefault(); show(); });
    window.addEventListener("popstate", () => restoreLink(null));
    rows.set([]);
    updateStatus("");
    byId("workspace").hidden = false;
    await restoreLink("replace");
  }

  byId("retry").addEventListener("click", () => location.reload());
  start().catch(() => updateStatus("The ranking data couldn’t load. Try again or use the ready-made lists.", true));
})();
