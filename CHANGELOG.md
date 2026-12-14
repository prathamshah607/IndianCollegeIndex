# Changelog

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
