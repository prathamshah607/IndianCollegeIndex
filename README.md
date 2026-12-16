# NIRF Institutional Data, 2019–2025

Every Indian college ranked by **NIRF** (National Institutional Ranking Framework) files a "Data Submitted by
Institution" PDF: intake, student numbers, placements, median salaries, Ph.D numbers, spending, research money,
patents and more. The PDFs are public but scattered, with one per college, per category, per year.

This project collects all of them for 2019–2025, reads every table into structured data, links each college to the
national AISHE register, and checks every value twice against the PDF.

| | |
|---|---|
| Filings | 6,214 (2019: 710 · 2020: 761 · 2021: 845 · 2022: 902 · 2023: 933 · 2024: 1,026 · 2025: 1,037) |
| Values | 955,579 table values in 382 fields, plus 77,491 list values (startups, patents, programmes …). Another 47,462 cells are printed "-", "NA" or "Nil" and are kept as such |
| Institutions | 860 by NIRF ID (the site shows 856 pages: 4 institutions filed under two IDs share one AISHE record and one page), of which 836 are linked to an AISHE record (the other 24 have no AISHE entry we could confirm; 7 of these were checked by hand) |
| Categories | All 17: Overall, University, College, Research, Engineering, Management, Pharmacy, Medical, Dental, Law, Architecture, Agriculture, Innovation, Open, Skill and State Public Universities, SDG Institutions |
| Checked | Every value read by two independent methods and found to agree, except 44 checked by hand (see [How it was checked](#how-it-was-checked)) |

**What these numbers are.** Everything here is what each college reported to NIRF, exactly as it reported it.
Nothing has been corrected or estimated. Where a college's figures don't add up, or it gave different figures for
the same batch in different years, the data keeps what it filed and the checks flag the difference.

---

## The data files

Everything is in this repository, under `nirf_data/`: the dataset, the source PDFs, every intermediate file and the
check results. The three largest files are stored compressed (`.gz`). pandas and most tools read them directly, or
unpack them with `gunzip -k`.

| File (in `nirf_data/`) | What it holds |
|---|---|
| `dataset/long.csv.gz` | **Start here.** One row per value: `nirf_id, inst_key, ranking_year, category, field, period, value, verified, printed, words, words_value, words_check` |
| `dataset/wide_<year>.csv` | One row per filing, one column per field, for that ranking year. Good for spreadsheets. |
| `dataset/lists.csv.gz` | Lists that are not fixed tables (startups, FDPs, new programmes …): `nirf_id, inst_key, ranking_year, category, list, item_no, item, column, value, verified, printed, words, words_value, words_check` |
| `dataset/fields.csv` | The field catalogue: section, row, column, which years report it, how many filings, the wording as printed, and notes |
| `dataset/submissions.csv` | One row per filing: `nirf_id, inst_key, institute, ranking_year, category, parser_version, values_reported` |
| `dataset/nirf.sqlite.gz` | All of the above in one SQLite file (tables `submissions`, `fields`, `vals`, `lists`, `institutions`). Unpack before use. |
| `institutions.csv` | One row per institution, linked to AISHE: code, official name, state, district, type, management, parent university, and how the link was made |
| `missing.csv` | 1,458 filings that should exist but are not in the data, each with the reason (see [Gaps](#gaps)) |
| `manifest.csv` | Every source PDF: URL, size, SHA-256, download time |
| `accuracy/` | The check results (see [How it was checked](#how-it-was-checked)) |
| `pdfs/<year>/<category>/<NIRF ID>.pdf` | The 6,214 source PDFs, exactly as downloaded from NIRF |
| `parsed/<year>/<category>/<NIRF ID>.json` | What the reader took from each PDF, before merging |
| `rankings/` | NIRF's ranking pages, as downloaded |
| `aishe/` | The AISHE register files used to link institutions |
| `reports/` | The reader's report for each year and category: sections found, any problems |
| `band_ids_<year>.csv`, `institutions_overrides.csv`, `institutions_review.csv` | Working files for finding band colleges' IDs and linking institutions |

### Columns you need to know

- **`nirf_id`**: NIRF's ID for one filing, e.g. `IR-E-U-0490`. The letters give the category (E = Engineering),
  then the type, then a number.
- **`inst_key`**: one institution across all its categories and years, e.g. `U-0490`. Use it to join a college's
  Engineering, Overall and Management filings, or its filings across years. For types `U` and `C` it is the AISHE
  code.
- **`ranking_year`**: the NIRF edition (2025 = the ranking published in 2025). The data inside is from earlier years.
- **`field`**: `section | row | column`, in lower case. Years inside a name are replaced by `{AY}` so the same
  field lines up across years. The actual year goes in `period`.
- **`period`**: the year a value belongs to, e.g. `2022-23`. **For placement tables it is the year the batch
  *entered*, not the year it graduated.** Empty when the field has no year.
- **`value`**: the number or text as reported. Commas are removed. A cell that is only a number is a number, even
  one that looks like a year (1,920 students); it is text only in a column whose header starts with "Year"
  ("Year of passing"). A cell that only starts with a number ("2 investors") is kept whole, as text. Blank cells
  are left out. Cells filled with "-", "NA" or "Nil" have an empty `value` (never zero) and the text in `printed`.
- **`words`, `words_value`, `words_check`**: many amounts are printed twice, in digits and in words
  ("8400000(Eight Lakh Forty Thousand)"). `value` is the digits; `words` is the text in words; `words_value` is the
  number the words spell; `words_check` compares them: `agree`; `differ` (under 5x apart, usually a word left out);
  `differ widely` (5x or more apart, e.g. ₹84 lakh in digits and ₹8.4 lakh in words: one of them is a typo, and
  nothing says which); `unreadable` (the words could not be read as a number, including words out of order such as
  "seventeen thousand forty seven thousand", or lakh/crore mixed with million; nothing is guessed). Neither side
  is ever corrected.
- **`verified`**: how the value was checked:
  - `read twice`: read by two independent methods, which agree.
  - `hand-checked`: checked one by one against the PDF text (19 values, each listed with a note in
    `accuracy/hand_checked.csv`).
  - `no value`: the cell held "-", "NA" or "Nil" (see `printed`).
  - `single-read` or `not checked`: not used in this release.

### Things to watch

- **Don't add up categories.** One institution files separately for Overall, Engineering, Management and so on, with
  different scopes. A university-wide filing is not like the filing of one of its colleges.
- **Colleges revise figures.** A placement batch usually appears in up to three filings in a row. Of 16,239 batches
  reported more than once, 4,577 differ in at least one figure (admitted, graduated, placed, median salary, higher
  studies). Other tables differ too. All versions are kept, and `accuracy/b_flags.csv` lists every differing figure.
- **2019 spending is by academic year, 2020 onward by financial year.** These are different definitions, so they are
  kept as separate fields. `fields.csv` has a note on both.
- **Some fields exist only in some years** because NIRF changed its forms. `ranking_years` in `fields.csv` says which.

### Examples

pandas:

```python
import pandas as pd
df = pd.read_csv("nirf_data/dataset/long.csv.gz", dtype=str)
salary = df[df.field.str.contains("median salary") & (df.ranking_year == "2025")]
```

SQLite (first `gunzip -k nirf_data/dataset/nirf.sqlite.gz`): the highest median salaries reported for 4-year UG
programmes, Engineering 2025:

```sql
SELECT s.institute, v.period AS entry_year, v.num AS median_salary
FROM vals v
JOIN fields f      ON f.id = v.field_id
JOIN submissions s ON s.id = v.submission_id
WHERE s.ranking_year = 2025 AND s.category = 'Engineering'
  AND f.field = 'ug [4 years program(s)]: placement & higher studies for previous 3 years | {AY} | median salary of placed graduates per annum(amount in rs.)'
ORDER BY v.num DESC LIMIT 10;
```

---

## How it was checked

The aim was a dataset whose accuracy can be shown, not just asserted. The checks are:

1. **A second, independent reading.** The main reader (`build/parse_nirf.py`) uses the PDF's table borders. A second reader
   (`check/check_second_extraction.py`) uses a different tool, poppler's `pdftotext`, and works only from the positions of
   the text. Every stored value was compared with what the second reader found in the same table, row and column.
   **Result: 1,033,026 values agree.** The other 44 are values the second reader could not place cleanly (long
   wrapped names, unusual characters, amounts written in words, rows with no label). Each was checked one by one
   against the PDF text and recorded with a note in `accuracy/hand_checked.csv`. All 44 match the stored value.
2. **Every value is in its PDF.** `check/check_accuracy.py` confirms that each value appears in the PDF's text under its
   own section heading. Result: 0 values not found in the PDF.
3. **The checker was tested.** `check/test_checkers.py` plants errors (changed digits, swapped values, shortened text) and
   confirms the checks catch them. Result: 1,480 of 1,480 caught.
4. **No values lost.** `check/check_overwrites.py` confirms that no value overwrote another while the tables were read.
5. **Nothing left out.** `check/check_completeness.py` starts from the PDF: every printed number must be in the data,
   every section must have at least one field, and every ticked questionnaire answer must be stored. Result: nothing
   missing in 6,214 filings.
6. **Consistency.** Male + female = total, state totals, placed + higher studies ≤ graduated, salary ranges, and
   the same batch across filings. These flag what *colleges* reported, not reading errors. The results are in
   `accuracy/b_flags.csv`, with a column saying whether the values involved were confirmed in the PDF.

Every source PDF is in `nirf_data/pdfs/`, and `manifest.csv` lists each one's SHA-256. Anyone can download a PDF
again from NIRF and confirm it is the same document.

---

## Gaps

`missing.csv` lists every filing we know of but could not include, and why:

- **Rank bands without IDs.** For colleges ranked in bands (e.g. 151–200), NIRF's pages give only the name, not the
  ID needed to find the PDF. Where the same college had an ID in another category, it was used.
- **Not hosted.** NIRF does not host PDFs for most band colleges.
- **Not served.** NIRF links the PDF, but the link returns an error (8 in 2023 Overall, 1 in 2025 Dental).

Band colleges are listed for 2023–2025 only. 2019–2022 band colleges are not yet in `missing.csv`.

---

## Building it yourself

### Website and D1 deployment

Build a D1 release from the dataset included in the repository. The build extracts the bundled SQLite database when needed.
Set `SITE_URL` when building for a different public origin.

```bash
python3 -m pip install -r requirements.txt
python3 site/build_d1.py
```

Run the release checks with Python and Node.js 22.13 or later.

```bash
python3 check/check_d1.py
python3 check/check_rank_db.py
node check/check_rank_worker.mjs
node check/test_search.js
```

`site/dist-d1/site.sql` imports into an empty D1 database. The deployment bundle contains the Pages handler, browser
assets, and a private Python Worker that renders the templates on request. Pages caches a byte-for-byte copy of the D1
release's SQLite snapshot for the browser's read-only SQL editor.

For a data refresh, import the new SQL into an inactive D1 database and update the `DATA` binding and
`DATASET_RELEASE` in the generated Pages configuration. Test that deployment in preview before promoting it.
Keep the preceding deployment and database available for rollback. Reuse the active `RENDERER` service for data-only
updates. For template or presentation changes, deploy a separate renderer and promote its binding after testing.

The live `indiancollegeindex` Pages project uses direct production deployments on `master`. Deploy the bundle from
`site/dist-d1` with Wrangler after configuring its D1 database and renderer bindings.

Each build generates `/sitemap.xml`, its numbered sitemap files, and `/robots.txt` as static Pages assets from that
release's indexable routes. The sitemap includes institution profiles and their category and filing pages; it excludes the 404 and pages
marked `noindex`. After deploying the D1 release, submit `/sitemap.xml` in Google Search Console. Set `SITE_URL` to
the public origin before building when deploying to a different domain.

### Dataset

Needs Python 3.10+ and poppler-utils (`sudo apt install poppler-utils`).

```bash
pip install -r requirements.txt
./maintain/update_year.sh 2025                 # ranking pages, IDs, PDFs, parse; then stops for a field review
./maintain/update_year.sh 2025 --from checks   # after the review: build, accuracy checks, missing list
python3 build/build_dataset.py              # rebuild only nirf_data/dataset/ from the parsed PDFs
```

The full procedure is in [MAINTENANCE.md](MAINTENANCE.md). It covers the yearly update, the AISHE refresh, changes
colleges make to past filings, and troubleshooting. nirfindia.org may block requests from cloud servers; it works
from an ordinary connection.

| Script | Does |
|---|---|
| `fetch/fetch_nirf.py` | Downloads ranking pages and PDFs (PDFs are saved byte-for-byte and never modified) |
| `build/build_id_directory.py` | Finds NIRF IDs for colleges in rank bands |
| `build/parse_nirf.py` / `build/parse_all.py` | Reads one PDF / every PDF into fields |
| `build/build_institutions.py` | Links institutions to the AISHE register |
| `build/build_dataset.py` | Builds the dataset files |
| `build/build_missing.py` | Writes `missing.csv` |
| `build/parse_rankings.py` | Writes `rankings.csv` (rank and scores) from the saved ranking pages |
| `check/check_accuracy.py`, `check/check_second_extraction.py`, `check/check_completeness.py`, `check/check_overwrites.py`, `check/test_checkers.py` | The accuracy checks |
| `check/check_year_basis.py`, `maintain/diff_fields.py`, `maintain/diff_institutions.py`, `check/check_source_changes.py` | Checks for changes between years and in the sources |
| `maintain/update_year.sh` | Runs the yearly update in order and stops where a person must decide |

---

## Sources and licences

- **Source:** NIRF, Ministry of Education, Government of India (nirfindia.org): the "Data Submitted by Institution"
  PDFs and the ranking pages. Institution details come from AISHE (aishe.gov.in). This project is not affiliated
  with NIRF, the Ministry of Education or AISHE.
- **Source documents:** the PDFs (`pdfs/`), ranking pages (`rankings/`) and AISHE files (`aishe/`) are NIRF's and
  AISHE's own publications, included unchanged so every figure can be checked against its source. They are not
  covered by this project's licences.
- **Code:** Apache License 2.0 ([LICENSE](LICENSE)).
- **Data** (everything else in `nirf_data/`: the dataset, the parsed files, `institutions.csv`, `missing.csv`
  and the check results): Open Database License (ODbL)
  1.0 ([LICENSE-DATA-ODbL.txt](LICENSE-DATA-ODbL.txt)). You may use, share and adapt it, including commercially, if
  you credit this project, and share any adapted database under the ODbL as well.
