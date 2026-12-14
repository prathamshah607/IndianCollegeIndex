# Plan: a "rank by any figure" page, powered by SQL in the browser

For: the Codex agent working in `site/`. Written 15 Dec 2026. Everything marked **measured** was tested on this
machine on that date; treat everything else as a decision to follow, not a guess to re-open.

---

## 1. What we are building

One page, `/rank/`, that shows a table of colleges ordered by any figure in our data, filtered any way. It must be
able to answer questions like:

- "Colleges in Maharashtra, ranked by how much they spent on their library"
- "Median salary of every IIT's 4-year B.Tech graduates, highest first"
- "Students per faculty member in every IIM"
- and everything in between: any figure × any filter (state, category, year, group such as IIT/NIT/IIM,
  government/private, name) × any order, plus extra columns.

Two ways to use it, on the same page:

1. **The form (default).** Plain dropdowns: *Which colleges?* → *Rank by what?* → *Highest or lowest first?* →
   *Also show…*. The form writes a SQL query and runs it. A reasonably smart person who has never written SQL
   should get any of the questions above in under a minute.
2. **"Show the SQL" (advanced).** The query the form wrote is shown in a text box. The user can edit it and run
   any read-only `SELECT`. Next to it: a short list of tables, columns and figure names with examples. This is
   how it "answers everything".

The SQL runs **in the visitor's browser** (SQLite compiled to WebAssembly, in a Web Worker). There is no server.
The site stays static on Cloudflare Pages.

## 2. Rules from the site owner (non-negotiable; read before writing any label)

- **This page is laptop-first** (owner's decision, 15 Dec 2026). The rest of the site is mobile first, but `/rank/`
  is the one page that deserves more throughput: design the full table layout for a laptop screen first. Phones
  get the same page and the same data, and may be slower. Show a short note at the top on small screens: "This
  page works best on a laptop or desktop. On a phone it may take a minute to load." If the database fails to load
  or open (out of memory, worker crash, download error), show a plain message saying so, with a link to the
  static ranked lists (`/<category>/<year>/<metric>/`), never a blank page.
- **Plain English.** Every figure has a one-sentence "how it is worked out". No jargon in the form.
- **No opinion on colleges.** Numbers and positions only. Never "best", "top", "better", "worse", "good",
  "improved"; no red/green; no score of our own. The position column is just "Position" in that list. Say on the
  page: *"This orders colleges by one figure they reported. It is not NIRF's ranking."* (the existing metric pages
  say the same, see `site/templates/metric.html`).
- **Show government data as it is.** No hand fixes to any NIRF/AISHE value. Values whose digits and words disagree
  widely (`words_check = 'differ widely'`) are never ranked (see `data.load()`); keep that.
- **Every row links to its source**: the college's filing page on our site and the NIRF PDF.
- **No admissions/cutoff data**, no outside sources. Build only from our database.
- **Figures on this page must equal the figures on the college pages.** Same filing, same batch, same formula.

## 3. Measured facts that drive the design

| What | Result |
|---|---|
| Existing `nirf_data/dataset/nirf.sqlite` | 94.6 MB raw, 23.2 MB gzip: too big for a phone, and over Cloudflare Pages' **25 MiB per-file limit** |
| All 1,003,035 values, slimmed (ids + period + num + text), sorted by field, as SQLite | 23.5 MB raw, **8.1 MB gzip** |
| The same as Parquet (zstd), via DuckDB | **2.4 MB** |
| DuckDB-WASM 1.33 engine (`duckdb-eh.wasm`) | **35.9 MB raw, 8.1 MB gzip**: over the 25 MiB Pages limit, so it could only come from a third-party CDN |
| sql.js 1.17 engine (`sql-wasm.wasm`) | **0.69 MB raw, 0.34 MB gzip**, self-hostable |
| sql.js `create_aggregate("median", …)` | Works (tested in Node: opened the 23.5 MB file and ran a grouped `median()` in 42 ms) |
| Querying the existing 94.6 MB file in place (HTTP range requests, e.g. from GitHub Pages) | Rejected. Each example question reads ~15,400 of its 4 KB pages = **63 MB** (counted with `strace`), so a phone would download most of the file per question. GitHub also caps normal files at 100 MB, and Git LFS files can't be served by GitHub Pages. |
| The three example questions as SQL on the existing database | Each runs in 0.1–0.2 s **when written with window functions/CTEs**. The same questions written with correlated subqueries ran over 2 minutes. |

**Pitfalls the example questions exposed** (the design below exists to prevent them):

1. **Duplicate rows.** One institution files separately for Overall, University, Research, Engineering… In 2025,
   13 Maharashtra institutions have more than one filing. A naive "library spend in Maharashtra" lists Homi Bhabha
   National Institute three times with the same number.
2. **Matching a label loosely is wrong.** `row LIKE '%library%'` also catches "other expenditure on creation of
   capital assets (for … library, lab …)". The site already fixed exactly this bug (`data.SPEND`, matched by how the
   label *starts*). 2019 spending is by academic year, 2020+ by financial year: separate fields.
3. **Raw "latest" ≠ the site's "latest".** The site picks the latest batch that has *both* the figures it needs
   (`build_site.latest_batch`), drops "differ widely" values, and merges site-level college groups
   (`build_site.site_groups`). A query on raw values gives different numbers from the college pages.

So: **users must not have to query raw values to get normal answers.** We precompute every figure the site already
knows, with the site's own code, into a friendly table, and offer raw values only as an extra.

## 4. Decisions

### 4.1 Engine: sql.js (SQLite WASM), not DuckDB-WASM

- DuckDB-WASM's engine alone is 8.1 MB compressed before the first row shows, and 36 MB of WebAssembly to compile
  on a cheap phone. It cannot be hosted on Pages (25 MiB limit). Parquet's smaller data (2.4 MB vs 8.1 MB) does
  not make up for that, and the default view needs only the small curated file anyway (4.3).
- sql.js is 0.34 MB, self-hosted in `site/static/vendor/` (like maplibre), same SQL dialect as the
  `nirf.sqlite` people download from `/download/`, so a query learned here works on the download.
- SQLite has no `median()`/percentiles: register `median(x)` and `percentile(x, p)` with `create_aggregate`.
- Load the database file as `.sqlite.gz` and unpack with `DecompressionStream('gzip')` (no library needed). If the
  browser lacks it, show a plain message and links to the static metric pages.
- Run sql.js in a **Web Worker** so the page never freezes. Kill and restart the worker if a query runs longer than
  8 s ("This query took too long. Try narrowing it.").
- Fingerprint the vendor file and database names the way `asset()` already does for CSS/JS, and cache them long.

### 4.2 One place defines every figure: Python, at site build time

Add `site/explore.py`, called from `Site.build()` after the filings are prepared (`Site.__init__` already computes
`_pl`, `_tot`, `_faculty`, `_spend_ps` …). It **reuses** `program_metrics`, `general_metrics`, `compare_metrics`,
`latest_batch`, `data.spending`, `data.placements` etc. Do not write new parsing rules. If a figure needs a rule that
does not exist yet, stop and ask the owner.

### 4.3 Two database files

| File | Holds | Budget (gzip) | When loaded |
|---|---|---|---|
| `/data/rank/core.<hash>.sqlite.gz` | colleges, filings, figure catalogue, curated figure values, the wide table | **10.1 MB, approved by the owner** (66.6 MB unpacked, all held in browser memory; that is why the page is laptop-first). No split. | When `/rank/` opens |
| `/data/rank/full.<hash>.sqlite.gz` | everything in core **plus** `raw_values` | ≤ 12 MB (raw alone measured 8.1 MB) | Only when the user ticks "Include every figure as printed in the filings (about N MB download)" |

The full file contains the core tables too, so the worker just swaps to it (no ATTACH needed). Each file must stay
under 25 MiB.

### 4.4 Tables (names and columns are user-facing: keep them readable)

```
colleges        college_id, slug, name, city, state, district, management, type, aishe_code, page_url,
                other_names (every other name the college filed under, from submissions.institute, " | " separated)
college_groups  college_id, grp            -- 'IIT', 'NIT', 'IIM', 'IIIT', 'IISER', 'AIIMS', 'NLU', … (from groups.csv, 4.6)
filings         filing_id, college_id, nirf_id, ranking_year, category, category_name, filing_url, pdf_url,
                nirf_rank (text as printed), nirf_rank_num (number or NULL), nirf_band ('101-150' or NULL), nirf_score
figures         figure, label, unit ('money'|'pct'|'num'|'ratio'|'dec'|'grade'), formula, group_name
                ('Placements', 'Students', 'Teachers', 'Spending', 'Research', 'Hospital', 'Innovation',
                'Sustainability', 'NIRF rank'), programme (NULL or 'ug4', 'pg2', …), default_order ('high'|'low'),
                caution (NULL or sentence)
figure_values   filing_id, figure, period, value, detail, is_latest
                -- every year the college pages chart (spending per financial year, research money per year, batch
                -- figures per entry year …) plus the single "latest" value; is_latest = 1 marks the one the college
                -- page shows as the headline figure.
latest          one row per filing: filing_id, college, state, category, ranking_year, group(s), then ONE COLUMN PER
                FIGURE (is_latest values), named by the figure key with "_" (median_salary_ug4, library_spend,
                students_per_faculty …). A real table, not a view, for speed.
raw_values      (full file only) filing_id, section, row, col, period, num, text, digits_words_disagree
                -- section/row/col as printed (fields.as_printed), so people can read them.
```

Indexes: `figure_values(figure, filing_id)`, `filings(ranking_year, category)`, `raw_values(section, row)`.

`latest` is what makes SQL easy for a non-expert:
```sql
SELECT college, state, library_spend FROM latest
WHERE state = 'Maharashtra' AND ranking_year = 2025 ORDER BY library_spend DESC;
```

### 4.5 One row per college ("Any category")

The form's category list starts with **"Any category: one row per college"**, then each NIRF category. With "Any",
each college appears once: its filing with the **widest scope that has the chosen figure**, in this order: Overall,
University, State Public University, Open University, Skill University, College, then the subject categories in
`data.CATEGORY_ORDER`, then Research, Innovation, SDG. Always show which filing a row came from (a small
"from its Overall 2025 filing" line) so nothing is hidden. Implement this as a SQL view `one_per_college` so the
advanced user gets it too. Group by the site's college key (`site_groups`), so a row's link is the college page.

Year: default is the latest NIRF edition. Also offer **"Each college's most recent filing"** (colleges that didn't
file in 2025 still appear, with their year shown).

### 4.6 College groups (IIT, NIT, IIM …): a reviewed file, not a regex at runtime

Name patterns tested on `institutions` found: IIT 23, IIM 21, NIT 24, IISER 5, AIIMS 7, IIIT (Indian + International)
6, National Law Universities 12. Generate `site/groups.csv` (`inst_key, name, grp`) once with a script, then
**stop and show it to the owner to check by hand** (this is our own matching, which the owner wants vetted).
The build reads only the CSV.

Already decided by the owner: **International Institutes of Information Technology (Hyderabad, Bangalore,
Bhubaneswar) are in the IIIT group.** Still to raise at review: IIM S-15962 with no city in its name, NLUs named
only "National Law University", and anything new the script finds.

### 4.8 Pick any colleges you want

Groups are not enough: people want their own shortlist ("VIT, Manipal Institute of Technology, SRM, DJ Sanghvi").
So "Which colleges?" has a **college picker**:

- A text box with a **type-ahead dropdown**. Typing shows matching colleges as "Name · City, State", so two
  similar names can be told apart. Tapping one adds it as a removable chip. This is all the help people need to
  find the full name; **no acronym or nickname matching**.
- Matching: ignore case and punctuation (dots removed, so "S.R.M." is "srm"). Match the start of any word in the
  name, the other names it filed under (`colleges.other_names`) and the city, **plus one extra word per name: its
  initials, skipping of/and/the/for/in** ("Vellore Institute of Technology" → "vit"). No hand-made nickname list.
  Measured on the data (15 Dec 2026):

  | Typed | Word start only | With initials |
  |---|---|---|
  | vit | nothing (a plain substring search finds only "SaVITribai Phule Pune University") | Vellore IT, Vishwakarma IT, Vignan IT and Science |
  | mit | MIT World Peace University, Marathwada Mitra Mandal's College of Pharmacy | the same, plus Manipal Institute of Technology |
  | srm | the two SRM dental colleges and S.R.M. Institute of Science and Technology | the same plus one extra |
  | sanghvi | Dwarkadas J. Sanghvi College of Engineering | the same |
  | iit | one unrelated institute | all 23 IITs (plus that one) |

  Extra matches are fine: the dropdown shows the city and state, and the person picks.
- Groups can be chips too: typing "IIT" offers "All IITs (23)" at the top, then the individual IITs. So "all IITs
  plus VIT" is two chips.
- The chips are the selection (all chips together). No chips means all colleges. Category, year, state and
  government/private still narrow it.
- A picked college that did not report the chosen figure is **never silently dropped**: it is listed under
  "did not report this figure" with the reason it is missing (no filing in that category/year, or that figure not
  in its filing).
- Up to 50 chips. They go in the page URL (`c=slug1,slug2&g=IIT`), so a shortlist can be shared on WhatsApp.
- In SQL the picker becomes a plain `WHERE college_id IN (…)`, so the user can see and edit the list in "Show
  the SQL".

### 4.7 Programmes

Placement figures exist per programme (UG 4-year, PG 2-year, …). When the chosen figure is per-programme, show a
programme dropdown; default to the programme most colleges in the selection report (same rule as
`Site.lists()`'s `main`).

## 5. The page

### Laptop (design this first)

A real table: position, college (link), the figure, extra columns, period, filing, source. Sticky header and
first column. Clicking a column header re-sorts (and updates the SQL text). Form in a side column or a top bar.
Use the width: many columns and rows on screen at once.

### Phone (same page, follows the laptop design)

The form and results below, stacked in one column. The "best on a laptop" note sits above it.

```
Rank colleges by any figure
This orders colleges by one figure they reported. It is not NIRF's ranking.

Try: [Library spending in Maharashtra] [IIT B.Tech median salary] [IIM students per teacher] [more ▾]

Which colleges?
  [ Type a college or group…            ]   ← type-ahead dropdown (4.8)
  (VIT, Vellore ×) (All IITs ×) (Dwarkadas J. Sanghvi College… ×)
  Category [Any category: one row per college ▾]   Year [NIRF 2025 ▾]
  State [All ▾]   Group [All ▾]   Run by [Government / Private / All ▾]   Name has [      ]
Rank by
  [Library spending ▾]   (Programme [UG 4-year ▾] when relevant)
  Order (•) Highest first  ( ) Lowest first
Also show  [+ add a column] (up to 3)
                                                 [Show]

23 colleges · Library spending, latest financial year reported
How it is worked out: … (formula sentence)    ⚠ caution sentence if any
3 colleges in this selection did not report this figure [show them]

┌──────────────────────────────────────────┐
│ 1  Homi Bhabha National Institute        │
│    ₹54.44 crore                          │
│    2023-24 · Mumbai · Overall 2025 filing│
│    Source PDF                            │
└──────────────────────────────────────────┘
…
[Download as CSV]   [Show the SQL]
```

- Cards on phones; each card is one tap target to the college page, with a separate "Source PDF" link.
- Equal values share a position. Colleges without the figure are left out, with a count and a link to list them.
- Money in lakh/crore like the rest of the site. Move the formatting in `compare.js` (`money`, `show`) into one
  shared `static/format.js` and use it in both places.
- Presets ("Try:") are just prepared form states. Write 10–12, including the three above and e.g. hospital beds
  in Medical, patents granted in Innovation, women's share in Engineering, research money per teacher, NIRF score,
  and one shortlist preset (VIT, Manipal Institute of Technology, SRM Institute of Science and Technology,
  Dwarkadas J. Sanghvi College of Engineering: median salary, 4-year UG).

### "Show the SQL"

- A `<textarea>` with the generated SQL (formatted, readable), a Run button, and the results table under it.
- Allow only one statement that starts with `SELECT` or `WITH`. Open the database read-only
  (`PRAGMA query_only = 1`) anyway.
- Show at most 1,000 rows on screen, all rows in the CSV.
- A "Tables and figures" panel: the tables in 4.4 with one line each, and a searchable list of figure names →
  labels → formulas. Plus 6 example queries that teach: `latest` + `WHERE`, `one_per_college`, `figure_values` over
  years ("library spending of IIT Bombay, every year"), `median()` by state, joining `college_groups`, and one
  `raw_values` query.
- Error messages in plain English (map SQLite's "no such column: x" → "There is no column called x. See the list
  of columns below.").

### Shareable

The page URL holds the form (`?c=&g=&cat=&year=&state=&by=&prog=&order=&cols=`; `c` = picked college slugs,
`g` = picked groups) or a custom query (`?sql=`), so a
link reproduces the table. Anything in the URL is data: render every cell with `textContent`, never `innerHTML`
(college names and text values come from PDFs).

### Without JavaScript / for search engines

The static HTML lists the presets as links to the existing static metric pages (`/<category>/<year>/<metric>/`),
which already rank one figure per category and year. Add `/rank/` to the nav ("Rank"), the home page, and a
"Rank by more figures" link on each metric page.

## 6. Steps, each ending with a report to the owner

The owner wants a short plain-English report and a pause **after each step**. No commits, pushes or deploys
without asking.

0. **Before starting.** `git status`: there are uncommitted changes in `site/` (build_site.py, site.css, templates,
   new context.py). Ask the owner whether they are to be committed first; don't build on top of them blindly. Check
   no other site build or dataset job is running (`ps`); run one heavy job at a time.
1. **Groups file** (4.6). Generate `site/groups.csv`, report counts and the doubtful rows. Stop for review.
2. **Database export** (`site/explore.py`, 4.2–4.5). Build both files. Report sizes against the budgets, row
   counts per table, and how many figures. Then the **parity test** (step 2b).
   - 2b. `check/check_rank_db.py`: for every college in `dist/data/college/*.json`, every figure value there equals
     the same filing's `is_latest` value in `core.sqlite`. Zero differences, or explain each one.
   - 2c. Golden questions: run the three example questions on `core.sqlite` and on raw values (the queries in
     Appendix A). Report both results side by side; differences must be explained by 3.1–3.3 and nothing else.
3. **Worker + query layer, no UI.** `static/rank-worker.js`: load, unpack, open, register `median`/`percentile`,
   run with time limit, return rows. Test in Node with the real file. Report load time and query times.
4. **Laptop UI**, then the **phone layout** of the same page. Report with screenshots at 1280 px and 360 px wide.
5. **SQL mode, CSV, shareable links, help panel.**
6. **Checks before calling it done.**
   - Every label and sentence read against rule 2 (no judgement words, "not NIRF's ranking" visible).
   - Time to first table on a cold load, measured and reported: on this laptop with Chrome DevTools "Fast 4G", and
     with "Mid-tier mobile" + "Fast 4G". No target for phones; report the numbers whatever they are.
   - Force a load failure (e.g. block the database URL in DevTools) and confirm the plain failure message and the
     link to the static lists appear.
   - Lighthouse on `/rank/` (desktop).
   - Every preset gives a table. Tie positions, empty results and colleges without the figure all look right.
   - The picker: typing "vit", "manipal", "srm", "sanghvi", "mit" and "iit" on a phone each offers the right
     college or group within the first few dropdown rows; a shared link with chips opens with the same chips.
   - Each file in `dist/` stays under 25 MiB; total file count stays under 20,000 (Pages limit).

## 7. Not in scope

Charts on this page, saving queries to an account, any server, natural-language questions ("ask in English"),
new parsing rules, new data sources, admissions data.

---

## Appendix A: the three example questions on the existing database (measured, 15 Dec 2026)

These run on `nirf_data/dataset/nirf.sqlite` and are the "raw" side of step 2c. They show the shape of the answer,
**not** the figures the page should show (see 3.1–3.3).

```sql
-- Library spending, Maharashtra, NIRF 2025 filings, latest financial year: 82 rows, 0.16 s.
-- Has duplicates (one per filing) and is matched loosely: exactly what the page must avoid.
WITH x AS (SELECT s.inst_key, s.category, v.period, v.num,
   row_number() OVER (PARTITION BY v.submission_id ORDER BY v.period DESC) rn
 FROM vals v JOIN fields f ON f.id = v.field_id JOIN submissions s ON s.id = v.submission_id
 WHERE s.ranking_year = 2025 AND f.section LIKE '%capital expenditure%' AND f.row LIKE '%/ library%'
   AND v.num IS NOT NULL)
SELECT i.nirf_name, x.category, x.period, x.num FROM x JOIN institutions i USING (inst_key)
WHERE rn = 1 AND i.state = 'Maharashtra' ORDER BY num DESC;

-- IIT median salary, 4-year UG, Engineering 2025, latest entry batch: 23 rows, 0.11 s.
WITH x AS (SELECT s.institute, v.period, v.num,
   row_number() OVER (PARTITION BY v.submission_id ORDER BY v.period DESC) rn
 FROM vals v JOIN fields f ON f.id = v.field_id JOIN submissions s ON s.id = v.submission_id
 WHERE s.ranking_year = 2025 AND s.category = 'Engineering' AND s.institute LIKE 'Indian Institute of Technology%'
   AND f.field LIKE 'ug [4 years program(s)]: placement%median salary%' AND v.num IS NOT NULL)
SELECT institute, period AS entry_year, num FROM x WHERE rn = 1 ORDER BY num DESC;

-- IIM students per faculty member, Management 2025: 21 rows, 0.17 s.
WITH fac AS (SELECT v.submission_id sid, v.num fac FROM vals v JOIN fields f ON f.id = v.field_id
   WHERE f.section = 'faculty details' AND f.row = 'number of faculty members entered'),
 stu AS (SELECT v.submission_id sid, sum(v.num) stu FROM vals v JOIN fields f ON f.id = v.field_id
   WHERE f.section LIKE 'total actual student strength%' AND f.col LIKE '%total students%' GROUP BY 1)
SELECT s.institute, fac, stu, round(1.0 * stu / fac, 1) AS per_fac
FROM submissions s JOIN fac ON fac.sid = s.id JOIN stu ON stu.sid = s.id
WHERE s.ranking_year = 2025 AND s.category = 'Management' AND s.institute LIKE 'Indian Institute of Management%'
ORDER BY per_fac;
```

On the page, the same three should be one-liners on `latest` / `one_per_college`, e.g.:

```sql
SELECT college, library_spend FROM one_per_college
WHERE state = 'Maharashtra' AND ranking_year = 2025 ORDER BY library_spend DESC;

SELECT college, median_salary_ug4 FROM latest JOIN college_groups USING (college_id)
WHERE grp = 'IIT' AND category = 'Engineering' AND ranking_year = 2025 ORDER BY median_salary_ug4 DESC;

SELECT college, students_per_faculty FROM latest JOIN college_groups USING (college_id)
WHERE grp = 'IIM' AND category = 'Management' AND ranking_year = 2025 ORDER BY students_per_faculty;
```

(`library_spend` does not exist yet as a figure: the site charts library spending per year but has no single
"latest library spending" metric. Add it in step 2 from `data.spending(f, "capital")["Library"]`, latest financial
year, with the 2019 academic-year figures left out, the same as the charts.)
