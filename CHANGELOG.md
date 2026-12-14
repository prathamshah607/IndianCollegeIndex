# Changelog

## 1.1 (unreleased)

Parser v0.12 and an audit of the checkers and the fetch script (every hole below was shown by planting it):

- **2025 "Sustainable Living Practices" answers were missing** from all 260 filings that have the questionnaire
  (a list of "•" answers, not a table). Now one field per question, ticked answers joined with "; ": 1,492 fields.
  Nothing else changed in any filing, apart from one name that held an undecodable "(cid:12)" character.
- **One withdrawn college was placed in the wrong city**: IR-N-N-71 (Faculty of Dental Sciences, Varanasi) was
  listed in Mumbai, taken from the next row of NIRF's page. City, state and map pin corrected.
- New `check/check_completeness.py`: starts from the PDF and reports anything printed that is not in the data.
- `maintain/update_year.sh` gates read only the current step's output. Before, an old log line or report could
  pass a failed parse, a crashed check or an overwritten value.
- `verified` labels: a second reading counts only if it covered every year and the current parsed files; a
  "hand-checked" label holds only while the value is the one that was checked.
- Second reader: text compared including punctuation; where a column is blank, the values' columns are now
  confirmed from their positions on the page.
- `check_source_changes.py` could not see a changed rank or score (99% of rows compared only the ID).
- `fetch_nirf.py` never overwrites a saved PDF and writes files atomically; a network error on a file whose name
  contains "404" is no longer counted as "NIRF does not serve it".
- Now: 955,579 table values in 382 fields, 77,491 list values; 1,033,026 read twice and in agreement, 44 checked by
  hand (two earlier hand checks were for the "(cid:12)" name, which both readers now read).

Parser v0.11: every rule in the parser was measured on all 6,214 filings and checked against the PDFs. Six rules
damaged data in 1.0. All values were re-read; the result was compared field by field with 1.0 and every difference
falls into one of the fixes below (no number changed value).

- **Numbers that look like years were stored as text** (1.0's worst bug). A count of 1,920 women students was kept
  as the text "1920". 3,350 values in 1,523 filings: student counts, intake, admitted, graduated, placed, approved
  seats. Now numbers. A bare 4-digit cell is a year only in a column headed "Year ..." ("Year of passing").
- **Rows of such numbers were read as column headers**: 112 rows lost and the rows below mislabelled (30 faculty
  counts, 47 Ph.D counts, hospital beds and OPD rows, consultancy client counts). Recovered.
- **A row of numbers with no label was read as a header**: 3 open-university batches recovered.
- **A 2-column table's header row was read as a question** (3 Skill Universities). Fixed.
- **Text starting with a number was cut to that number** ("2 investors" -> 2): 106 cells now keep their text.
- **Amounts in words were dropped.** They are now kept and checked against the digits: new columns `words`,
  `words_value`, `words_check` in `long.csv`, `lists.csv` and SQLite. 189,970 agree; 1,662 differ by 5x or more
  (e.g. 84 lakh in digits, 8.4 lakh in words); neither side is corrected.
- **"-", "NA", "Nil" cells** now have a row with an empty value and the text in `printed` (verified: `no value`).
- **Contact details removed from lists**: the FDP "Contact Details of (PC)" column (1,557 cells: addresses, phone
  numbers, e-mails) and a phone number in one coordinator's name.
- **Checks**: the second reader had copied the parser's year rule, so both made the same mistake and agreed; it now
  reads numbers by its own rule. New `check/check_values.py` checks meaning, not text: no number stored as text, no
  number used as a row or column name (both 0; on 1.0's files it finds 3,350 and 27). It is part of
  `maintain/update_year.sh` and stops the run on a parser bug.
- Verification: 1,031,406 values read twice and in agreement; 46 checked one by one (27 new: the recovered rows);
  0 values not in their PDF; 0 values overwritten; 1,480 of 1,480 planted errors caught.
- Colleges' own figures, reported in `accuracy/values_check.csv`: male + female != total in 42 of 17,173
  programme rows (372 rows with only one of the two in 1.0 were all the year bug; now 0).

- **A one-answer question inside the Ph.D table** (Medical 2022-2025, 200 filings): "Number of students
  pursuing PG (MD/MS/DNB) program" was filed as a row of the Ph.D-graduates table, under its last year. Now its
  own field (`... | Number of students pursuing PG (MD/MS/DNB) program | value`); the number is unchanged.
- **Amounts in words read wrongly**: "one thousand twenty two crore" was read as 1,000 + 22 crore. A scale word now
  multiplies everything before it at a smaller scale; words out of order ("seventeen thousand forty seven
  thousand") or mixing lakh/crore with million are `unreadable`, not guessed. Of 203,334 amounts in words, 230
  more agree with their digits (160 had been called `differ widely`) and 538 garbled ones became `unreadable`.

Linking and lists (`build_institutions.py`, `build_id_directory.py`, `build_missing.py`), audited the same way:

- **4 wrong AISHE links removed** (836 linked, was 840). A code match is now accepted only when the AISHE record is
  in NIRF's state: C-16504 (SVCET, Chittoor, Andhra Pradesh) pointed at a same-named college in Thiruvallur,
  Tamil Nadu. Three more are set by hand with evidence in `institutions_overrides.csv`: C-41309 (Bharati
  Vidyapeeth College of Engineering, Pune, linked to Marathwada Mitra Mandal's), C-54626 (Girijananda Chowdhury,
  Guwahati, linked to its Tezpur campus), N-116 (Pacific Dental College linked to a general college).
- **Display names were chosen at random** when two names tied (a Python set's order changes each run), so a
  rebuild could switch College of Engineering, Pune and COEP Technological University. Now the name in the
  latest NIRF top list, else the latest PDF: 35 names changed, mostly to the current name after a rename.
- **Band IDs from a name alone** (same name, other city): 5 of 15 were a different college (e.g. Presidency
  College Bengaluru given Presidency College Chennai's ID). These no longer get an ID; the 10 correct ones are
  marked `checked:` with the evidence. No PDF was affected: every PDF downloaded this way is the right college.
- **`missing.csv`: 1,458** (was 1,449). Band colleges without an ID were keyed by name, so same-named colleges
  ("Government Arts College" in Salem, Chennai, Cuddalore) overwrote each other, and a wrongly given ID hid the
  college behind the other college's filing. 9 colleges added back, 5 moved to "band: no ID found".

Website (`site/`), audited the same way: the Ph.D-graduates chart added the MD/MS/DNB count above (643 instead
of 5 for one college); where two filings give the same year, the table now shows both figures (they differ for
909 Ph.D, 434 research and 336 consultancy figures); an OPD figure 30x a college's other years (2 of 449) and a
recycled share over 100% (3 of 30) are not charted or ranked; a value that is not zero is never labelled "0";
a filed 0 is shown as 0, not as "not reported".

## 1.0 (14 Dec 2026)

First release.

- Ranking years 2019–2025, all 17 categories: 6,214 filings, 953,818 table values in 362 fields, 79,039 list values.
- 860 institutions; 840 linked to an AISHE record (20 have no AISHE entry; 4 of these confirmed by hand).
- Parser v0.10.
- Verification: 1,032,838 values read twice by independent methods and in agreement; 19 checked one by one
  (`accuracy/hand_checked.csv`); 0 values not found in their PDF; 1,473 of 1,473 planted errors caught.
- 2019 spending tables (academic year) kept separate from 2020+ (financial year).
- `missing.csv`: 1,449 known filings not included (bands without IDs, not hosted, not served), 2023–2025.
- Everything is in the git repository: dataset (large files gzip-compressed), the 6,214 source PDFs, parsed
  files, ranking pages, AISHE files and check results.
