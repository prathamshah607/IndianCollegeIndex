# Maintaining the NIRF dataset: the yearly update

Who this is for: whoever adds a new NIRF year (and the yearly AISHE refresh) to this dataset, a year from now,
with no memory of how it was built. Follow it top to bottom. Every step says what to run, what a good result
looks like, and what to do when it isn't.

Written 14 Dec 2026, after building 2019–2025 (6,214 filings, parser v0.10, every value verified).
`README.md` describes the dataset and how it was checked; `CHANGELOG.md` has the history; this file is the
procedure.

---

## 0. The yearly job on one page

**Short version:**

```bash
./maintain/update_year.sh 2026                 # snapshot -> ids -> download -> parse -> review, then STOPS for you
#   ...fill nirf_data/field_changes_2026.csv, edit build/build_dataset.py if needed (§3.5-3.6)
./maintain/update_year.sh 2026 --from checks   # checks -> missing; stops if anything is not fully verified
# then by hand: AISHE refresh + maintain/diff_institutions.py (§6), check/check_source_changes.py (§5), release (§7)
```

`maintain/update_year.sh` runs one job at a time, logs to `nirf_data/update_<year>.log`, refuses to start while another
pipeline job is running, and stops at the first bad result with the section of this file to read.
Options: `--from STEP`, `--only STEP`, `--dry-run`, `--all-years` (re-parse every year: needed after any parser
change), `--proof` (also run `check/check_overwrites.py` + `check/test_checkers.py`). The steps by hand:

| # | Step | Command (year 2026 as the example) | Good result | Time |
|---|---|---|---|---|
| 1 | Snapshot the current release | see §2 | a dated copy in `nirf_data/releases/` | 1 min |
| 2 | Ranking pages + band IDs | `python3 build/build_id_directory.py --target 2026 --years 2019-2026` | `band_ids_2026.csv`, few blank IDs | ~5 min |
| 3 | Download every PDF | the loop in §3.3 | no `failed` rows except known 404s | ~1–2 h |
| 4 | Parse the new year | `python3 build/parse_all.py --years 2026`, then `python3 build/parse_rankings.py` | `PARSE issues 0, crashes 0`; rankings written (it stops if a score does not follow from its parts) | ~2 min |
| 5 | Review new/changed fields | §3.5 | every new field explained | 30–60 min |
| 6 | Re-check year basis (academic vs financial) | `python3 check/check_year_basis.py 2026` (§3.6) | no table changed label | 2 min |
| 7 | Run all accuracy checks | §4 | 0 not-in-PDF, 0 disagree | ~3 min |
| 8 | Resolve anything flagged | §4.3 | every value "read twice" or "hand-checked" | varies |
| 9 | Detect retroactive changes | §5 | changes listed and handled | ~1 h |
| 10 | Refresh AISHE + institutions | §6 | closures and new codes reviewed | ~30 min |
| 11 | Rebuild + release | §7 | verification line clean, changelog written | 15 min |

**Rules that apply throughout** (each one learned the hard way):
- **One heavy job at a time, at most 8 workers.** Two 20-worker PDF jobs at once crashed the machine.
  Check nothing is running first: `ps -eo pid,cmd | grep -E "python3 (check_|parse_all|build_)" | grep -v grep`.
- **Never edit or delete a PDF.** They are the evidence. The manifest holds their SHA-256.
- **If the parser changes in any way, re-parse every year, not just the new one**, then re-run every check (§4).
  `build/build_dataset.py` marks every value "not checked" if the check results are older than the parsed files, so a
  forgotten re-check shows up instead of passing silently.
- **Time a small test before saying how long anything will take.**
- Data is shown "as reported by the college to NIRF". Never correct a college's figure; flag it.

---

## 1. Setup (new machine)

- Python 3.10+, `pip install requests pdfplumber pandas openpyxl`.
- `pdftotext` (poppler-utils, `sudo apt install poppler-utils`): the independent second reader uses it.
- No `sqlite3` command-line tool is needed: use Python's `sqlite3` module.
- Disk: ~80 MB of PDFs per year, plus ~200 MB of dataset files.
- NIRF's server: bare `Mozilla/5.0` gets HTTP 403; the User-Agent in `fetch/fetch_nirf.py` works. `HEAD` requests always
  return 404, so the scripts only use `GET`. Keep a delay (0.75 s) between requests.

---

## 2. Before you start: snapshot

Everything later is compared against the last release, so keep a copy of it (`./maintain/update_year.sh <year> --only
snapshot` does this). Include `rankings/`: `fetch/fetch_nirf.py` overwrites saved ranking pages when it runs.

```bash
d=nirf_data/releases/$(date +%Y-%m-%d)
mkdir -p $d && cp -r nirf_data/dataset nirf_data/institutions.csv nirf_data/manifest.csv nirf_data/rankings \
  nirf_data/aishe nirf_data/missing.csv $d/
```

---

## 3. Adding the new year

### 3.1 When to start
NIRF publishes rankings each year (usually Aug–Sep; the 2026 release was delayed by a Madras High Court case).
Colleges post their own filings on their websites earlier. Those use AISHE codes in many IDs, which helps
linking, but **only use the PDFs on NIRF's server** as the source.

### 3.2 Ranking pages and band IDs

```bash
python3 build/build_id_directory.py --target 2026 --years 2019-2026
```

This saves every ranking page for those years under `nirf_data/rankings/<year>/<category>/` (pages already on disk
are not fetched again), then finds IDs for **band** colleges (ranks 101–300). Band pages list only name, city and
state, so IDs are matched by name + city against every year's top lists. Output: `nirf_data/band_ids_2026.csv`.

- Good result: most rows have `nirf_id`. Blank ones are colleges that were never in any top list, or whose name is
  in a top list only **in another city**: those get no ID, and the note names the candidate ("same name, other
  city: C-1406 (Bengaluru, Karnataka) - not confirmed"). Names repeat across towns (2023-2025: 5 of 15 such
  matches were a different college, e.g. Presidency College Bengaluru vs Chennai). Check each one: same college
  if the PDF's page-1 name matches, or the band town lies in the candidate's district (Sriperumbudur is in
  Kancheepuram). Then fill `nirf_id` and write `checked: <evidence>` in `matched_on`. Re-running step 2 rewrites
  the year's file, so do this after it.
- **Which bands NIRF hosts PDFs for** (checked 2023–2025): only **Engineering 101–200**. Engineering 201–300 and
  every other category's bands return 404 even with the right ID. Make `band_ids_2026_hosted.csv` = the Engineering
  rows with band 150 or 200 (same columns). **Re-check this every year**: run step 3.3 once with the full
  `band_ids_2026.csv` for one other category and see whether everything 404s.
- 2019–2022 Engineering ranked 200 colleges individually (no bands). 2023+: top 100 + bands.
- Research ranking pages link only graph images, but the PDFs are at the usual path.
- **New category?** It appears as a new folder under `rankings/2026/`. Check its ID letter (§8) and that
  `fetch/fetch_nirf.py` finds IDs on its page.

### 3.3 Download every PDF

```bash
y=2026
for d in nirf_data/rankings/$y/*/; do
  c=$(basename "$d")
  python3 fetch/fetch_nirf.py --year $y --category $c --limit 1000 --delay 0.75 --out nirf_data --download-only \
    2>&1 | grep -E "FAILED|PDFs on disk|No institute"
done
python3 fetch/fetch_nirf.py --year $y --category Engineering --limit 1000 --delay 0.75 --out nirf_data --download-only \
  --ids-file nirf_data/band_ids_${y}_hosted.csv 2>&1 | grep -E "FAILED|PDFs on disk"
```

(`./maintain/update_year.sh 2026 --only download` runs exactly this.)

- Pace: ~70 PDFs/min. Detach long runs: `setsid nohup ... > log 2>&1 < /dev/null &`.
- PDF URL: `https://www.nirfindia.org/nirfpdfcdn/<year>/pdf/<Folder>/<ID>.pdf`. The folder name is read from the
  ranking page because its case varies (2019 uses `PHARMACY/`). If a whole category fails, check this first.
- Re-running is safe: PDFs already `ok` in the manifest are skipped.
- **Failures:** `grep ",$y,.*failed" nirf_data/manifest.csv`. Re-run once (network). Anything still 404 is a
  report NIRF links but does not serve (8 such in 2023 Overall). Try the folder in upper and lower case, then
  record it as missing (§7).
- The University PDF is the same filing as the Overall PDF plus a NAAC section. Both are kept, under their category.

### 3.4 Parse the new year

```bash
python3 build/parse_all.py --years 2026          # ~10 PDFs/s with 8 workers; then rebuilds the dataset
```

- Good result: the `TOTAL` line it prints ends `PARSE issues 0, crashes 0`.
- Per-category reports: `nirf_data/reports/2026_<Category>.txt`. `PARSE:` lines are structural problems (a value
  with no column name, two values for one field in one row, no heading found). **Fix them before going on.**
  `DATA:` / `NOTE:` lines are the college's own figures looking odd: not our problem, leave them.
- The parser has **no list of known sections**: it reads every table under its bold heading. A new table in the
  form needs no code; a new layout might (see §9).

### 3.5 Review new and changed fields (the step that needs judgement)

Each PDF field name embeds years ("Sanctioned Intake | UG | 2024-25"). `build/build_dataset.py` replaces years with
`{AY}` so a question lines up across ranking years. When NIRF rewords a question, it shows up as a **new field**
and the old one stops. `python3 maintain/diff_fields.py 2026` lists both, grouped by table, with a PDF to open for each,
in `nirf_data/field_changes_2026.csv` (fill its `decision` column). Tables with both new and stopped fields are the
likely rewordings. By hand, the same comparison against the snapshot:

```python
import pandas as pd
new = pd.read_csv("nirf_data/dataset/fields.csv", encoding="utf-8-sig", dtype=str)
old = pd.read_csv("nirf_data/releases/<date>/dataset/fields.csv", encoding="utf-8-sig", dtype=str)
y = "2026"
only_new = new[new.ranking_years.str.fullmatch(y)]                          # fields that exist only this year
stopped = new[~new.ranking_years.str.contains(y) & new.ranking_years.str.contains(str(int(y) - 1))]
print(only_new[["field", "filings_reporting"]].to_string()); print(stopped[["field", "filings_reporting"]].to_string())
```

For each field that appears only in the new year, decide which of these it is:

| Case | Example from 2019–2025 | What to do |
|---|---|---|
| Same question, reworded | median salary gained "per annum" (2023) | add `(old, new)` to `RENAMES` in `build/build_dataset.py` (the checks import it) |
| Heading changed, a question under it didn't | Medical Ph.D heading gained "(including … MD/MS/DNB)" in 2020; the DM/MCh question merged, the Ph.D counts did not | rename **only** the unchanged field |
| Questions moved to a new heading | 2024 "sustainability details" Q1–5 moved in 2025 | a pattern like `MOVED` in `build/build_dataset.py` |
| **Definition changed** | maintenance spend excludes rent from 2021; spending by academic year (2019) vs financial year (2020+) | keep separate, add a line to `NOTES` explaining both |
| Genuinely new question | 2025 environment tables | nothing |
| A list of items (one per row) | FDP courses, startups, grants | add the section to `LIST_SECTIONS` |

Rule: **merge only when the question and its meaning are identical.** When unsure, keep separate with a note.
Check the wording in two real PDFs (old and new year), not just the field names.

### 3.6 Check the year basis

The 2019 spending tables were by **Academic Year**, from 2020 by **Financial Year**: the same "2017-18" meant
different periods. Compare the new year's year labels with the previous year's:

```bash
python3 check/check_year_basis.py 2025 > /tmp/basis_old.txt; python3 check/check_year_basis.py 2026 > /tmp/basis_new.txt
diff /tmp/basis_old.txt /tmp/basis_new.txt        # ~1 min each (reads every 10th PDF; --every 1 for all)
```

Counts will differ; **a table whose label (Academic/Financial/Calendar) changed is what matters.**
Last known state: intake and placement = Academic Year; spending (2020+), sponsored research, consultancy,
executive development, incubation = Financial Year; patents = Calendar Year. If a table changes basis, treat it
as a definition change (§3.5): see `basis()` in `build/build_dataset.py`.

---

## 4. Accuracy checks (every update; every re-parse)

### 4.1 Run them, in this order, one at a time

```bash
python3 check/check_second_extraction.py --jobs 8          # (c) second reading: intake, placement, salary, spending
python3 check/check_second_extraction.py --jobs 8 --rest   #     Ph.D, research, consultancy, PCS, student strength
python3 check/check_second_extraction.py --jobs 8 --others #     everything else, incl. Innovation lists
python3 build/build_dataset.py                             # attaches the `verified` status to every value
python3 check/check_accuracy.py --jobs 8                   # (a) value in its PDF section, (b) consistency   ~30 s
python3 check/check_values.py                              # (d) what the values MEAN; exits 1 on a parser bug
python3 check/check_completeness.py --jobs 8               # (e) is everything the PDF prints in the data?
```

Run the three (c) groups over **every** year. `--years` is for trying things out: `build_dataset.py` then marks
every value `not checked` rather than trusting a partial run.

Proof runs, whenever the parser or the checker changes:

```bash
python3 check/check_overwrites.py --jobs 8   # ~12 min: no value overwritten inside the parser. value->different must be 0
python3 check/test_checkers.py               # ~1 min: plants errors in memory; every one must be caught
```

### 4.2 What the checks do
- **(a)** `pdftotext` (a different PDF library from the parser's `pdfplumber`). Every number must appear in its
  own section's text; text compared ignoring case and spacing. "elsewhere_only" = found in the PDF but not in its
  section, almost always a table split across a page break (layout, not an error).
- **(b)** male + female = total; state split = total; placed + higher studies <= graduating; median salary present
  and within ₹50k–₹1 crore; admitted <= 1.2 × intake; the same figure in different filings of one college.
  Flags whose values are all in the PDF are **the college's own numbers**: leave them as reported.
- **(c)** `pdftotext -layout` re-reads every table line by line and compares every cell with the stored value, in
  the right row and column. Wrapped text must match **in full** (a value cut off after its first line is a
  disagreement, not a pass).

- **(d)** `check_values.py` (added with parser v0.11). (a)-(c) compare text with text, so they passed when v0.10
  stored 3,350 counts as text ("1920" women students) and read rows of counts as column headers. (d) checks
  meaning: no value that is only a number may be stored as text (outside a "Year ..." column), and no row or
  column name may be a bare number (a data row read as a header). Both must be 0. It also reports, as the
  colleges' own figures: male + female vs total, the state split vs total, and amounts whose digits and words
  disagree (`values_check.csv`).
- **(e)** `check_completeness.py`. (a)-(d) start from what was stored, so a value never stored is invisible to
  them. (e) starts from the PDF: every printed number must be accounted for by a stored value, amount in words or
  "-"/"NA" cell of its section (or be part of a row or column name), every section heading must hold at least one
  field, and every ticked questionnaire answer must be stored.
- **Rule of thumb for any change to the parser:** run the new parser on every filing and compare field by field
  with the previous output before releasing. Every difference must fall into a class you expected; a number that
  changes value is a bug until shown otherwise.

### 4.3 Reading the results (`nirf_data/accuracy/`)

| File | Must be | If not |
|---|---|---|
| `summary.txt`: `number_not_in_pdf`, `text_not_in_pdf` | 0 | parser bug: find the PDF, fix `build/parse_nirf.py`, re-parse all years |
| `c_disagree.csv`, `c2_…`, `c3_…` | empty | open the PDF (`pdftotext -layout file.pdf - \| less`). Stored value wrong → parser bug. Stored right, reader wrong → add a row to `hand_checked.csv` (or fix the reader if there are many) |
| `c_unchecked.csv`, `c2_…`, `c3_…` | empty or tiny | the reader can't lay out that row. Check by eye, add to `hand_checked.csv` |
| `completeness.csv` | empty | something printed in a PDF is not in the data: parser bug (or a new layout: §9) |
| `b_flags.csv` | anything | informational. "possible extraction error" verdicts must be looked at |
| `check/check_overwrites.py`: `value->different` | 0 | parser bug: two rows written to one field name |
| `check/test_checkers.py` | all caught | the checker got weaker: fix before trusting any result |

`hand_checked.csv` columns: year, category, nirf_id, section, row, column, stored, pdf_says, checked_by, date, note.
Copy the first seven columns from the `c*_` row. Only add a row after reading the value in the PDF yourself.

**Done when** `build/build_dataset.py` prints `verification: read twice N, hand-checked M` and nothing else
("single-read", "DISAGREEMENT", "not checked", "hand check out of date" mean not done).

---

## 5. Retroactive changes

Three kinds, handled differently:

1. **A college revises an earlier year's figure in its new filing.** Normal: every filing repeats the previous
   years, and about 2% of repeated figures differ (≈20,500 in 2019–2025). Both versions are kept, each under its
   own `ranking_year`. Nothing to do. `b_flags.csv` lists them ("same figure across filings"). The site should
   show the latest filing's value and can say it was revised.
2. **NIRF replaces or removes an old PDF.** `fetch/fetch_nirf.py` skips PDFs it already has, so it **won't notice**.
   Run `python3 check/check_source_changes.py --years 2023 2024 2025` (network, ~70 PDFs/min; `--sample 20` for a quick
   test; `--resume` after an interruption). It re-downloads every PDF and ranking page, compares PDFs by SHA-256
   and ranking pages by the institutes listed, and writes `nirf_data/source_changes_<date>.csv`. Fresh copies of
   anything changed go to `nirf_data/source_changes/<date>/`; originals are never touched. If a file changed: keep the old one (rename it `<ID>.<first 8 of sha>.pdf`),
   store the new one, re-parse that year, note it in the changelog. If removed (404 now): keep ours, note it.
3. **A ranking page changes** (a college's rank corrected, a college added or removed). `check/check_source_changes.py`
   reports these too. `build/build_id_directory.py` reads saved pages from disk and `fetch/fetch_nirf.py` overwrites them, so
   snapshot `rankings/` first (§2).

---

## 6. AISHE refresh (yearly)

AISHE is the government register of institutions. Files come from AIKosh (Open Government Licence India):
the "AISHE dashboard" lists of universities, colleges and standalone institutions, downloaded as zips (copies of
the 2026 ones are in the project root). `build/build_institutions.py` needs, in `nirf_data/aishe/`:

| File | Kind |
|---|---|
| `All Universities AISHE Dashboard.xlsx` | university |
| `All Colleges AISHE Dashboard.xlsx` | college |
| `All Standalone.xlsx` | standalone |

and these columns: `Aishe Code`, `Name`, `State`, `District`, optional `Website`, `Year Of Establishment`,
`Location`, `College Type`/`Standalone Type`, `Manegement` (sic, AISHE's spelling), `University Aishe Code`,
`University Name`. **If AISHE renames a file or column, fix `build/build_institutions.py` (lines ~96–110), not the file.**

Steps:
1. Keep the old AISHE files and `institutions.csv` (the §2 snapshot does).
2. Put the new xlsx files in `nirf_data/aishe/` under the names above.
3. `python3 build/build_institutions.py` (~2 min). Writes `institutions.csv` and `institutions_review.csv`.
4. Compare with the snapshot: `python3 maintain/diff_institutions.py nirf_data/releases/<date>/institutions.csv` writes
   `nirf_data/institutions_changes.csv` (lost / gained / changed AISHE record, renamed, new, gone). By hand:
   ```python
   import pandas as pd
   new = pd.read_csv("nirf_data/institutions.csv", dtype=str); old = pd.read_csv("nirf_data/releases/<date>/institutions.csv", dtype=str)
   m = old.merge(new, on="inst_key", suffixes=("_old", "_new"), how="outer", indicator=True)
   lost = m[(m.aishe_code_old.notna()) & (m.aishe_code_new.isna())]       # had an AISHE record, now doesn't
   changed = m[m.aishe_code_old.notna() & m.aishe_code_new.notna() & (m.aishe_code_old != m.aishe_code_new)]
   print(len(lost), "lost;", len(changed), "changed;", (m._merge == "right_only").sum(), "new institutions")
   ```
5. For each **lost** one: was it closed, merged, or upgraded (colleges that become universities get a new U- code;
   NIRF keeps the old number)? Look it up. If upgraded, add a row to `institutions_overrides.csv`
   (`inst_key,aishe_code,reason`, with how you verified it). If closed, **keep the institution and all its past
   data**: AISHE dropping a college does not remove what it reported to NIRF.
6. Review `institutions_review.csv` (name matches that weren't direct code matches). Don't check website links:
   not our job.
7. Run `python3 build/build_directory.py`. It rebuilds the AISHE directory and refreshes the map lookup with one
   [bharatlas API request](https://bharatlas.com/docs). Previous district names are retained in the cache.

How linking works: the institution key is the last two parts of the NIRF ID (`IR-E-U-0490` → `U-0490`), the same in
every category and year. U/C/S numbers are AISHE codes, accepted when the AISHE record is in the same state as
NIRF's listing (a record in another state is left unlinked with a note: C-16504). I/N are not AISHE codes, and are
matched by name within the state (accepted only if score ≥ 0.90 and 0.05 ahead of the next candidate, or the city
matches). A name match can still be the wrong campus (C-54626 Guwahati matched the Tezpur campus): that is what
step 6 is for; a wrong one gets an override row with an empty `aishe_code`.
The display name (`nirf_name`) is the name in the latest NIRF top list the institution appears in, else on its
latest PDF: the current name after a rename. The site's page addresses are made from it.

---

## 7. Rebuild, record and release

1. `python3 build/build_dataset.py`: check the verification line (§4.3).
2. Missing reports: `python3 build/build_missing.py` writes `nirf_data/missing.csv`: every expected-but-absent filing
   (NIRF 404s, band colleges NIRF doesn't host, band colleges with no ID found) with the reason, and whether the same
   college has another filing that year. Known as of 2025: 8 in 2023 Overall, 1 in 2025 Dental (IR-N-N-71), the rest
   bands. Band years covered = those with a `band_ids_<year>.csv` (2023–2025).
3. Write a changelog entry: new year counts, parser version, fields added/renamed/split, retroactive changes,
   AISHE changes, and the verification line.
4. Update `README.md` / data dictionary if fields or meanings changed. Remember: for placement tables `period` is
   the cohort's **entry** year, not the graduation year.
5. Commit everything: the data lives in git. `git add -A` picks up the new PDFs, parsed files, ranking pages and
   the rebuilt dataset; `.gitignore` leaves out the three large raw files (their `.gz` copies, made by
   `build/build_dataset.py`, are committed instead), logs, and the dated snapshot folders. `git status` should show
   no file over 100 MB (GitHub's limit): `find nirf_data -size +90M -not -path '*/releases/*'` lists only the
   ignored raw files.
6. Tag the commit with the version (`git tag v1.1`), push, and upload the same version to Zenodo/Kaggle if used.
7. Publish the updated database to the live site (§7.1).

### 7.1 Publish the updated database to Cloudflare D1

Run this from your computer after rebuilding the dataset. Pushing the data to GitHub publishes the files there.
The website picks up the update when you deploy the matching database and Pages bundle to Cloudflare.

1. **Build the website release.** From the repository root, run the following commands. Keep the release ID printed
   by the build for the checks below.

   ```bash
   python3 -m pip install -r requirements.txt
   python3 site/build_d1.py
   python3 check/check_d1.py
   python3 check/check_rank_db.py
   ```

2. **Sign in and import into a fresh D1 database.** Use Wrangler's browser login and choose the Cloudflare account
   that hosts `indiancollegeindex`. Run these commands in the same terminal from the repository root. Save the
   database name and UUID that Wrangler prints. The query should return the release ID from step 1.

   ```bash
   npx wrangler login
   d1_name="nirf-$(date +%Y%m%d-%H%M%S)"
   npx wrangler d1 create "$d1_name" --update-config=false
   npx wrangler d1 execute "$d1_name" --remote --file=site/dist-d1/site.sql
   npx wrangler d1 execute "$d1_name" --remote --command="SELECT id FROM release;"
   ```

   See the [Wrangler D1 import guide](https://developers.cloudflare.com/d1/best-practices/import-export-data/).

3. **Point the Pages bundle at the new database.** Edit `site/dist-d1/wrangler.json`. Set `name` to
   `indiancollegeindex` and set the `DATA` binding's `database_name` and `database_id` to the name and UUID from
   step 2. Leave `DATASET_RELEASE` and `RENDER_VERSION` at the values from the build. For a data-only update,
   set the `RENDERER` binding's `service` to the Worker currently used by production. Find it in the project's
   **Settings → Bindings** in Cloudflare. If templates or renderer code changed, deploy the renderer bundled in
   `site/dist-d1/renderer` as a separate Worker and use its name for `RENDERER`.

4. **Test a preview, then publish.** Run the preview command first. Open the URL Wrangler prints and check a
   college page with updated data, `/rank/`, and the SQL editor. In production, confirm that `X-NIRF-Release`
   matches the ID from step 1. The new release gets its own cache keys.
   [Cloudflare Pages deployment guide](https://developers.cloudflare.com/pages/get-started/direct-upload/)

   ```bash
   cd site/dist-d1
   npx wrangler pages deploy assets --project-name=indiancollegeindex --branch=d1-preview
   ```

   Run the production commands from the same directory once the preview checks pass.

   ```bash
   npx wrangler pages deploy assets --project-name=indiancollegeindex --branch=master
   curl -fsS -D - -o /dev/null https://indiancollegeindex.pages.dev/
   ```

Keep the previous production deployment and its D1 database available. To roll back, open the preceding
production deployment in Cloudflare Pages and choose **Rollback to this deployment**.
[Cloudflare Pages rollback guide](https://developers.cloudflare.com/pages/configuration/rollbacks/)

---

## 8. Reference: facts about NIRF (verified)

- ID format `IR-<category letter>-<type>-<number>`. Category letters: O Overall/University/State Public University
  (shared), C College, R Research, E Engineering, M Management, P Pharmacy, D Medical, N Dental, L Law,
  A Architecture, G Agriculture, I Innovation, V Open University, S Skill University, B SDG. Type U/C/S = the number
  is an AISHE code; I/N = not.
- One institution = one number across categories and years (until AISHE gives it a new code; NIRF doesn't).
- Each filing repeats the previous 2–3 years of figures.
- Templates differ by category: Innovation (I) and SDG (B) have no placement or expenditure tables.
- Amounts are printed as number + words ("888250 (Eight Lakh…)"); the parser keeps the number, drops the words row.
- Ph.D headings embed a cut-off year that changes yearly; the dataset strips years from headings.
- Duplicate row labels happen (a college listing "UG [4 Years]" twice; many FDP courses in one year): the parser
  numbers later ones "(2)", "(3)" since v0.9.
- Long Innovation lists can run to hundreds of rows. The "list of people → counts only" privacy rule applies only
  to tables headed "Faculty" (v0.10). If NIRF adds a faculty roster, check that rule still holds.
- Some PDFs use fonts with undecodable glyphs: text shows "(cid:12)". Leave as is (pdftotext can't read it either).

---

## 9. Troubleshooting

| Symptom | Likely cause | Fix |
|---|---|---|
| HTTP 403 on everything | User-Agent | use the one in `fetch/fetch_nirf.py` |
| Every PDF of a category 404s | PDF folder name case | check the link on the ranking page |
| Band IDs blank | college never in a top list | AISHE code + open the PDF's page 1 to confirm the name |
| `PARSE: ... no column name` | new table layout (merged header cells) | inspect the table, adjust `flatten()` in `build/parse_nirf.py`, re-parse all years |
| Field split across years | heading or wording changed | §3.5 |
| Many `c*_unchecked` rows in one filing | a layout the second reader doesn't follow (wrapped text, label above values, a wrapped word equal to a heading) | look at `pdftotext -layout` output around the row; fix `check/check_second_extraction.py`, then re-run `check/test_checkers.py` |
| `check/test_checkers.py` misses | the checker accepts something it shouldn't | fix before trusting any check result |
| Machine freezes | two parallel jobs | one job at a time, `--jobs 8` |
| Everything "not checked" | check results older than `parsed/` | re-run §4 |

---

## 10. Tools for each step (all built 14 Dec 2026)

| Step | Tool |
|---|---|
| whole sequence | `maintain/update_year.sh` |
| new/stopped fields | `maintain/diff_fields.py` |
| year basis | `check/check_year_basis.py` |
| accuracy | `check/check_accuracy.py`, `check/check_second_extraction.py`, `check/check_overwrites.py`, `check/test_checkers.py` |
| retroactive changes | `check/check_source_changes.py` |
| AISHE changes | `maintain/diff_institutions.py` |
| missing reports | `build/build_missing.py` |
| rank and scores | `build/parse_rankings.py` |

Still a person's job: deciding what each new field is (§3.5), resolving flagged values (§4.3), downloading the
AISHE files (§6), deciding what to do about changed sources (§5), and the release (§7).
