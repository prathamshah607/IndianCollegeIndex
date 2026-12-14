(function () {
  "use strict";

  const app = document.getElementById("rank-app");
  const byId = id => document.getElementById(`rank-${id}`);
  const form = byId("form");
  const controls = form.elements;
  const number = new Intl.NumberFormat("en-IN");
  const groupOrder = ["Placements", "Students", "Teachers", "Spending", "Research", "Hospital", "Innovation", "Sustainability", "NIRF rank"];
  const presets = [
    { label: "Library spending in Maharashtra", figure: "library_spend", state: "Maharashtra" },
    { label: "IIT B.Tech median salary", figure: "median_salary_ug4", category: "Engineering", group: "IIT" },
    { label: "IIM students per teacher", figure: "students_per_faculty", category: "Management", group: "IIM" },
    { label: "Hospital beds in Medical", figure: "hospital_beds", category: "Medical" },
    { label: "Patents granted in Innovation", figure: "patents_granted", category: "Innovation" },
    { label: "Share of women in Engineering", figure: "women", category: "Engineering" },
    { label: "Research money per teacher", figure: "research_per_teacher" },
    { label: "NIRF score in Engineering", figure: "nirf_score", category: "Engineering" },
    { label: "B.Tech salary for four colleges", figure: "median_salary_ug4", category: "Engineering",
      colleges: ["U-0490", "C-7252", "U-0473", "C-33777"] },
    { label: "University research funding", figure: "research_funding", category: "University" },
    { label: "Engineering Ph.D graduates", figure: "phd_graduates", category: "Engineering" },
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

  function searchWords(text) {
    return text.toLowerCase().normalize("NFKD").replace(/\p{M}/gu, "").replaceAll(".", "")
      .split(/[^\p{L}\p{N}]+/u).filter(Boolean);
  }

  function collegePicker(catalogue, onChange) {
    const input = byId("picker"), list = byId("suggestions"), chips = byId("chips"), status = byId("picker-status");
    const ignored = new Set(["of", "and", "the", "for", "in"]);
    const colleges = catalogue.colleges.map(college => {
      const names = [college.name, ...college.other_names.split(" | ")].map(searchWords);
      const initials = names.map(words => words.filter(word => !ignored.has(word)).map(word => word[0]).join(""));
      const words = new Set([...names.flat(), ...initials, ...searchWords(college.city || "")]);
      return { key: `c:${college.college_id}`, ids: [college.college_id], slug: college.slug, label: college.name,
               location: [college.city, college.state].filter(Boolean).join(", "), words };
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
        const remove = element("button", "×");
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
        status.textContent = "You can pick up to 50 colleges or groups.";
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
      const terms = searchWords(input.value);
      if (!terms.length) {
        close();
        return;
      }
      const groupMatches = terms.length === 1 ? Array.from(groups.entries())
        .filter(([name, entry]) => name.toLowerCase().startsWith(terms[0]) && !selected.has(entry.key))
        .map(([, entry]) => entry) : [];
      const matched = [];
      for (const entry of colleges) {
        if (selected.has(entry.key)) continue;
        const scores = terms.map(term => entry.words.has(term) ? 0 : Array.from(entry.words).some(word => word.startsWith(term)) ? 1 : 2);
        if (scores.every(score => score < 2)) matched.push([entry, scores.reduce((sum, score) => sum + score, 0)]);
      }
      matched.sort((left, right) => left[1] - right[1]);
      suggestions = [...groupMatches, ...matched.map(([entry]) => entry)].slice(0, 10);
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
      status.textContent = suggestions.length ? "" : "No colleges or groups match that name.";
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

  function extraColumns(figures) {
    const box = byId("extra-columns"), add = byId("add-column");
    const options = figures.map(figure => ({ key: figure.figure, label: figure.label, group: figure.group_name }));
    function append(value = "", focus = false) {
      if (box.children.length >= 3) return;
      const row = element("div", undefined, "rank-extra-field");
      const select = element("select");
      select.setAttribute("aria-label", "Extra figure");
      select.append(new Option("Choose a figure", ""));
      groupedOptions(select, options);
      select.value = value;
      const remove = element("button", "×");
      remove.type = "button";
      remove.setAttribute("aria-label", "Remove extra column");
      remove.addEventListener("click", () => {
        row.remove();
        add.hidden = false;
        add.focus();
      });
      row.append(select, remove);
      box.append(row);
      add.hidden = box.children.length >= 3;
      if (focus) select.focus();
    }
    function clear() { box.replaceChildren(); add.hidden = false; }
    add.addEventListener("click", () => append("", true));
    return {
      selected: () => [...new Set(Array.from(box.querySelectorAll("select"), select => select.value).filter(Boolean))],
      clear,
      restore(keys) {
        clear();
        for (const key of keys) if (options.some(option => option.key === key)) append(key);
      },
    };
  }

  function renderTable(rows, figure, extras, filters, sort) {
    const columns = [
      { key: "position", title: "Position", kind: "position" },
      { key: "college", title: "College", kind: "college" },
      { key: figure.figure, title: figure.label, kind: "figure", unit: figure.unit },
      ...extras.map(extra => ({ key: extra.figure, title: extra.label, kind: "extra", unit: extra.unit })),
      { key: "period", title: "Period", kind: "period" },
      { key: "category", title: "Filing", kind: "filing" },
      { key: "pdf_url", title: "Source", kind: "source" },
    ];
    const header = element("tr");
    header.setAttribute("role", "row");
    const sorted = filters.sortBy || figure.figure;
    const direction = filters.sortBy ? filters.sortOrder : filters.order;
    for (const column of columns) {
      const cell = element("th", undefined, `rank-col-${column.kind}`);
      cell.scope = "col";
      cell.setAttribute("role", "columnheader");
      if (column.kind === "source") {
        cell.textContent = column.title;
      } else {
        const button = element("button", column.title, "rank-sort");
        button.type = "button";
        button.addEventListener("click", () => sort(column.key));
        if (column.key === sorted) cell.setAttribute("aria-sort", direction === "low" ? "ascending" : "descending");
        cell.append(button);
      }
      header.append(cell);
    }
    byId("head").replaceChildren(header);
    byId("rows").replaceChildren(...rows.map(row => {
      const tr = element("tr");
      tr.setAttribute("role", "row");
      for (const column of columns) {
        const cell = element("td", undefined, `rank-col-${column.kind}`);
        cell.setAttribute("role", "cell");
        cell.dataset.label = column.title;
        if (column.kind === "college") {
          const name = link(row.college, row.page_url);
          name.classList.add("rank-college-link");
          cell.append(name);
          if (row.city) cell.append(element("small", row.city));
        } else if (column.kind === "filing") {
          cell.append(link(`${row.category_name} ${row.ranking_year}`, row.filing_url));
        } else if (column.kind === "source") {
          const pdf = link("Source PDF", row.pdf_url);
          pdf.setAttribute("aria-label", `Source PDF for ${row.college}`);
          cell.append(pdf);
        } else {
          cell.textContent = column.unit ? CollegeFormat.show(column.unit, row[column.key]) : row[column.key];
        }
        tr.append(cell);
      }
      return tr;
    }));
  }

  function renderMissing(rows) {
    byId("missing").hidden = !rows.length;
    byId("missing").open = false;
    const count = number.format(rows.length);
    byId("missing-title").textContent = `${count} ${rows.length === 1 ? "college" : "colleges"} in this selection did not report this figure`;
    byId("missing-list").replaceChildren(...rows.map(row => {
      const item = element("li");
      item.append(link(row.name, row.page_url), element("span", row.reason === "no_filing"
        ? "No filing for the selected category and year." : "This figure is missing from the eligible filing."));
      return item;
    }));
  }

  async function start() {
    updateStatus("Loading ranking data…");
    const [query, sqlPage] = await Promise.all([import(app.dataset.queryUrl), import(app.dataset.sqlUrl)]);
    const { RankDatabase, RankUnavailableError, programmeQuery, rankQueries, namedRows, readCatalogue,
            readRankLink, rankLink, tableColumnsQuery } = query;
    const unavailable = error => updateStatus(error.message || "The ranking data couldn’t load.", true);
    const db = new RankDatabase({
      databaseUrl: app.dataset.databaseUrl, workerUrl: app.dataset.workerUrl,
      loaderUrl: app.dataset.loaderUrl, wasmUrl: app.dataset.wasmUrl,
    }, { onCrash: unavailable });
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
    groupedOptions(controls.figure, [...families.values()]);
    const picker = collegePicker(catalogue, () => updateProgrammes().catch(handleQueryError));
    const extras = extraColumns(catalogue.figures);
    const years = catalogue.years.map(row => row.ranking_year);
    setOptions(controls.category, "Any category: one row per college", catalogue.categories.map(row => [row.category, row.category_name]));
    controls.year.replaceChildren(...years.map(year => new Option(`NIRF ${year}`, year)), new Option("Each college’s most recent filing", "recent"));
    const states = [...new Set(catalogue.colleges.map(row => row.state).filter(Boolean))].sort();
    setOptions(controls.state, "All", states.map(state => [state, state]));
    setOptions(controls.group, "All", Array.from(picker.groups.keys(), name => [name, name]));
    const editor = sqlPage.setupSqlEditor({
      byId, figures: catalogue.figures, year: years[0],
      readTables: async tables => namedRows(await db.query(tableColumnsQuery(tables), { maxRows: Infinity })),
      run: sql => showSql(sql),
    });

    let manualProgramme = false, programmeUpdate = 0, request = 0, lastFilters, downloadUrl, shareUrl;

    function scope() {
      return { ...picker.selection(), state: controls.state.value, category: controls.category.value,
               year: controls.year.value, group: controls.group.value, management: controls.management.value,
               name: controls.name.value.trim() };
    }

    function chooseFigure(key, programme = "") {
      programmeUpdate += 1;
      const family = families.get(key);
      controls.figure.value = key;
      const options = [...family.options.keys()].filter(Boolean).sort(programmeOrder);
      byId("programme-field").hidden = !options.length;
      controls.programme.replaceChildren(...options.map(value => new Option(programmeLabel(value), value)));
      manualProgramme = options.includes(programme);
      if (manualProgramme) controls.programme.value = programme;
      controls.order.value = family.options.get(controls.programme.value).default_order;
    }

    async function updateProgrammes(filters = scope()) {
      const family = families.get(controls.figure.value);
      const version = ++programmeUpdate;
      if (byId("programme-field").hidden || manualProgramme) return;
      const reported = namedRows(await db.query(programmeQuery(filters)));
      if (version !== programmeUpdate || manualProgramme) return;
      const match = reported.find(row => family.options.has(row.programme));
      if (match) controls.programme.value = match.programme;
    }

    function handleQueryError(error) {
      if (error instanceof RankUnavailableError) unavailable(error);
      else byId("progress").textContent = error.message;
    }

    function shareResult(result, state, historyMode, fileName) {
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
      shareUrl = url.href;
      byId("share").disabled = false;
      byId("share-url").hidden = true;
      byId("share-status").textContent = "";
    }

    byId("share").addEventListener("click", async () => {
      if (!shareUrl) return;
      try {
        await navigator.clipboard.writeText(shareUrl);
        byId("share-url").hidden = true;
        byId("share-status").textContent = "Link copied.";
      } catch {
        const input = byId("share-url");
        input.value = shareUrl;
        input.hidden = false;
        input.focus();
        input.select();
        byId("share-status").textContent = "Copy this link to share the results.";
      }
    });

    function sort(key) {
      if (!lastFilters) return;
      const filters = { ...lastFilters };
      if (key === filters.figure) {
        filters.order = filters.order === "high" ? "low" : "high";
        if (families.get(controls.figure.value).options.get(controls.programme.value)?.figure === key) {
          controls.order.value = filters.order;
        }
      }
      if (key === "position" || key === filters.figure) {
        delete filters.sortBy;
        delete filters.sortOrder;
      } else {
        filters.sortOrder = filters.sortBy === key && filters.sortOrder === "low" ? "high" : "low";
        filters.sortBy = key;
      }
      show(filters);
    }

    async function show(filters, { historyMode = "push", sortBy, sortOrder } = {}) {
      const id = ++request;
      byId("progress").textContent = "Ordering colleges…";
      try {
        if (!filters) {
          const colleges = scope();
          await updateProgrammes(colleges);
          if (id !== request) return;
          const figure = families.get(controls.figure.value).options.get(controls.programme.value).figure;
          filters = { ...colleges, figure, order: controls.order.value, extras: extras.selected().filter(key => key !== figure) };
          if (["college", "period", "category", "ranking_year", ...filters.extras].includes(sortBy)) {
            filters.sortBy = sortBy;
            filters.sortOrder = sortOrder === "high" ? "high" : "low";
          }
        }
        const queries = rankQueries(filters);
        const [results, missing] = await Promise.all([db.query(queries.results, { withCsv: true }),
                                                     db.query(queries.missing, { maxRows: Infinity })]);
        if (id !== request) return;
        const rows = namedRows(results);
        const figure = figures.get(filters.figure);
        const count = number.format(results.rowCount);
        byId("results-title").textContent = results.rowCount
          ? `${count} ${results.rowCount === 1 ? "college" : "colleges"} · ${figure.label}` : `No colleges reported ${figure.label.toLowerCase()}`;
        byId("formula").textContent = figure.formula;
        byId("caution").textContent = figure.caution || "";
        byId("caution").hidden = !figure.caution;
        byId("empty").hidden = !!results.rowCount;
        byId("table-frame").hidden = !rows.length;
        byId("row-limit").hidden = results.rowCount === rows.length;
        byId("row-limit").textContent = `Showing the first ${number.format(rows.length)} rows.`;
        const selectedExtras = filters.extras.map(key => figures.get(key));
        renderTable(rows, figure, selectedExtras, filters, sort);
        renderMissing(namedRows(missing));
        lastFilters = filters;
        editor.query(queries.results);
        editor.clear();
        byId("results").hidden = false;
        byId("progress").textContent = "";
        shareResult(results, { ...filters, family: familyKey(figure), programme: figure.programme }, historyMode, "nirf-ranking.csv");
      } catch (error) {
        if (id === request) handleQueryError(error);
      }
    }

    async function showSql(sql, historyMode = "push") {
      const id = ++request;
      editor.message("Running query…");
      byId("progress").textContent = "";
      try {
        const result = await db.query(sql, { withCsv: true });
        if (id !== request) return;
        editor.render(result);
        editor.message("");
        byId("results").hidden = true;
        lastFilters = undefined;
        shareResult(result, { sql }, historyMode, "nirf-query.csv");
      } catch (error) {
        if (id !== request) return;
        if (error instanceof RankUnavailableError) unavailable(error);
        else editor.message(error.message);
      }
    }

    function setControl(control, value, fallback = "") {
      const match = [...control.options].find(option => option.value.toLowerCase() === (value || "").toLowerCase());
      control.value = match ? match.value : fallback;
    }

    function restoreLink(historyMode) {
      const state = readRankLink(location.search);
      if (state.sql !== null) {
        editor.open(true);
        editor.query(state.sql);
        return showSql(state.sql, historyMode);
      }
      editor.open(false);
      const figure = figures.get(state.family);
      const family = families.has(state.family) ? state.family : (figure && familyKey(figure));
      chooseFigure(families.has(family) ? family : "students", state.programme || figure?.programme || "");
      picker.restore(state.collegeSlugs, state.groupChips);
      setControl(controls.category, state.category);
      setControl(controls.year, state.year, years[0]);
      setControl(controls.state, state.state);
      setControl(controls.group, state.group);
      setControl(controls.management, state.management);
      setControl(controls.order, state.order, controls.order.value);
      controls.name.value = state.name || "";
      extras.restore(state.extras);
      return show(undefined, { historyMode, sortBy: state.sortBy, sortOrder: state.sortOrder });
    }

    function applyPreset(preset) {
      const figure = figures.get(preset.figure);
      picker.select(preset.group ? [`g:${preset.group}`] : (preset.colleges || []).map(id => `c:${id}`));
      controls.category.value = preset.category || "";
      controls.state.value = preset.state || "";
      controls.year.value = years[0];
      controls.group.value = controls.management.value = controls.name.value = "";
      extras.clear();
      chooseFigure(familyKey(figure), figure.programme || "");
      show();
    }

    for (const [index, preset] of presets.entries()) {
      if (!figures.has(preset.figure)) continue;
      const button = element("button", preset.label);
      button.type = "button";
      button.addEventListener("click", () => applyPreset(preset));
      byId(index < 3 ? "presets" : "more-presets").append(button);
    }
    controls.figure.addEventListener("change", () => {
      chooseFigure(controls.figure.value);
      updateProgrammes().catch(handleQueryError);
    });
    controls.programme.addEventListener("change", () => { manualProgramme = true; });
    for (const name of ["year", "category", "state", "group", "management", "name"]) {
      controls[name].addEventListener("change", () => updateProgrammes().catch(handleQueryError));
    }
    form.addEventListener("submit", event => { event.preventDefault(); show(); });
    window.addEventListener("popstate", () => restoreLink(null));
    chooseFigure("students");
    updateStatus("");
    byId("workspace").hidden = false;
    await restoreLink("replace");
  }

  byId("retry").addEventListener("click", () => location.reload());
  start().catch(() => updateStatus("The ranking data couldn’t load. Try again or use the static ranked lists.", true));
})();
