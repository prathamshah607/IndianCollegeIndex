#!/bin/bash
# maintain/update_year.sh - add a new NIRF ranking year, start to finish (MAINTENANCE.md). One job at a time, 8 workers.
#
#   ./maintain/update_year.sh 2026                  run every step; stops at the first bad result, and ALWAYS stops after
#                                          "review" so a person can look at new fields before the checks run
#   ./maintain/update_year.sh 2026 --from checks    resume at a step
#   ./maintain/update_year.sh 2026 --only missing   run one step
#   ./maintain/update_year.sh 2026 --dry-run        print what would run
#   ./maintain/update_year.sh 2026 --all-years      re-parse EVERY year in the parse step (required if build/parse_nirf.py changed)
#
# Steps: snapshot ids download parse review checks proof missing
#   snapshot  copy the current release to nirf_data/releases/<date>/ (dataset, institutions, manifest, rankings, AISHE)
#   ids       ranking pages + band IDs (build/build_id_directory.py) and the hosted-band list (Engineering 101-200)
#   download  every PDF of the year (fetch/fetch_nirf.py, 0.75 s between requests; ~1-2 h)
#   parse     build/parse_all.py; must end "PARSE issues 0, crashes 0"
#   review    maintain/diff_fields.py + check/check_year_basis.py vs the previous year -> STOP for a person (MAINTENANCE.md §3.5-3.6)
#   checks    check/check_accuracy.py, check/check_second_extraction.py x3, build/build_dataset.py, check/check_values.py;
#             must end fully verified, with no number stored as text or used as a name
#   proof     check/check_overwrites.py + check/test_checkers.py (only with --proof, or after a parser/checker change)
#   missing   build/build_missing.py
# Not here (manual, see MAINTENANCE.md): the AISHE refresh (§6) and check/check_source_changes.py (§5, network, ~1.5 h).
set -euo pipefail
cd "$(dirname "$0")/.."     # run from the project folder, wherever this is called from

Y=${1:?usage: ./maintain/update_year.sh <year> [--from STEP | --only STEP] [--dry-run] [--all-years] [--proof]}
shift
FROM=""; ONLY=""; DRY=0; ALL=0; PROOF=0
while [ $# -gt 0 ]; do
  case "$1" in
    --from) FROM=$2; shift ;;
    --only) ONLY=$2; shift ;;
    --dry-run) DRY=1 ;;
    --all-years) ALL=1 ;;
    --proof) PROOF=1 ;;
    *) echo "unknown option $1"; exit 2 ;;
  esac
  shift
done
PREV=$((Y - 1))
STEPS="snapshot ids download parse review checks proof missing"
LOG=nirf_data/update_${Y}.log
started=0; [ -z "$FROM" ] && started=1

run() {      # print and run a command (or only print with --dry-run)
  echo "+ $*" | tee -a "$LOG"
  [ $DRY -eq 1 ] || "$@" 2>&1 | tee -a "$LOG"
}
stop() { echo "STOPPED at '$step': $*" | tee -a "$LOG"; exit 1; }
busy() {     # never start a heavy job while another one runs (two at once crashed the machine)
  if ps -eo cmd | grep -E "^python3? ([^ ]*/)?(parse_all|check_|build_dataset|fetch_nirf|build_id)" | grep -v grep >/dev/null; then
    stop "another pipeline job is running: wait for it (ps -eo pid,cmd | grep python3)"
  fi
}

for step in $STEPS; do
  [ "$step" = "$FROM" ] && started=1
  [ $started -eq 1 ] || continue
  [ -n "$ONLY" ] && [ "$step" != "$ONLY" ] && continue
  echo "=== $step  $(date '+%F %H:%M')" | tee -a "$LOG"
  [ $DRY -eq 1 ] || busy
  case $step in

  snapshot)
    d=nirf_data/releases/$(date +%F)
    run mkdir -p "$d"
    run cp -r nirf_data/dataset nirf_data/institutions.csv nirf_data/manifest.csv nirf_data/rankings nirf_data/aishe "$d/"
    [ -f nirf_data/missing.csv ] && run cp nirf_data/missing.csv "$d/" || true
    ;;

  ids)
    run python3 build/build_id_directory.py --target "$Y" --years "2019-$Y"
    run python3 - "$Y" <<'EOF'
import csv, sys
y = sys.argv[1]
src = f"nirf_data/band_ids_{y}.csv"
rows = [r for r in csv.DictReader(open(src, encoding="utf-8"))
        if r["category"] == "Engineering" and r["band"] in ("150", "200") and r["nirf_id"]]
out = f"nirf_data/band_ids_{y}_hosted.csv"
with open(out, "w", newline="", encoding="utf-8") as f:
    w = csv.DictWriter(f, fieldnames=list(rows[0]) if rows else ["category"]); w.writeheader(); w.writerows(rows)
print(f"{len(rows)} hosted band IDs (Engineering 101-200) -> {out}. Re-check once a year that other bands still 404.")
EOF
    ;;

  download)
    for d in nirf_data/rankings/$Y/*/; do
      c=$(basename "$d")
      run python3 fetch/fetch_nirf.py --year "$Y" --category "$c" --limit 1000 --delay 0.75 --out nirf_data --download-only
    done
    if [ -s "nirf_data/band_ids_${Y}_hosted.csv" ]; then
      run python3 fetch/fetch_nirf.py --year "$Y" --category Engineering --limit 1000 --delay 0.75 --out nirf_data \
        --download-only --ids-file "nirf_data/band_ids_${Y}_hosted.csv"
    fi
    if [ $DRY -eq 0 ]; then
      n=$(python3 -c "import csv; print(sum(1 for r in csv.DictReader(open('nirf_data/manifest.csv')) if r['year']=='$Y' and r['status']=='failed' and '404' not in r['error']))")
      [ "$n" -eq 0 ] || stop "$n downloads failed with network errors: re-run '--only download' (already-downloaded PDFs are skipped)"
      echo "404s (reports NIRF does not serve) are expected; build/build_missing.py records them." | tee -a "$LOG"
    fi
    ;;

  parse)
    if [ $ALL -eq 1 ]; then run python3 build/parse_all.py; else run python3 build/parse_all.py --years "$Y"; fi
    if [ $DRY -eq 0 ]; then
      tail -3 nirf_data/parse_all.log | grep -q "PARSE issues 0, crashes 0" \
        || stop "parse problems: see nirf_data/parse_all.log and nirf_data/reports/${Y}_*.txt (MAINTENANCE.md §3.4)"
    fi
    ;;

  review)
    run python3 maintain/diff_fields.py "$Y"
    run sh -c "python3 check/check_year_basis.py $PREV > nirf_data/year_basis_$PREV.txt"
    run sh -c "python3 check/check_year_basis.py $Y > nirf_data/year_basis_$Y.txt"
    echo "--- year basis: lines whose label differs between $PREV and $Y (counts will differ; look at the labels)" | tee -a "$LOG"
    [ $DRY -eq 1 ] || python3 - "$PREV" "$Y" <<'EOF' | tee -a "$LOG"
import sys
def load(y):
    out = {}
    for line in open(f"nirf_data/year_basis_{y}.txt", encoding="utf-8").read().splitlines()[1:]:
        parts = line.split(None, 2)
        if len(parts) == 3:
            out.setdefault(parts[2], set()).add(parts[1])
    return out
a, b = load(sys.argv[1]), load(sys.argv[2])
changed = [(t, a[t], b[t]) for t in sorted(set(a) & set(b)) if a[t] != b[t]]
for t, x, y in changed:
    print(f"  CHANGED  {t}: {sorted(x)} -> {sorted(y)}")
print(f"  {len(changed)} table(s) changed year basis" + ("  <- definition change: MAINTENANCE.md §3.6" if changed else ""))
EOF
    echo "STOP FOR REVIEW: fill the decision column in nirf_data/field_changes_$Y.csv, edit build/build_dataset.py" \
         "if needed (MAINTENANCE.md §3.5-3.6), then run: ./maintain/update_year.sh $Y --from checks" | tee -a "$LOG"
    [ -n "$ONLY" ] || exit 0
    ;;

  checks)
    run python3 check/check_accuracy.py --jobs 8
    run python3 check/check_second_extraction.py --jobs 8
    run python3 check/check_second_extraction.py --jobs 8 --rest
    run python3 check/check_second_extraction.py --jobs 8 --others
    run python3 build/build_dataset.py
    run python3 check/check_values.py || true    # exits 1 on a parser bug: the check below stops with a message
    if [ $DRY -eq 0 ]; then
      grep -qE "^  number (stored as text|used as a name) +0$" nirf_data/accuracy/values_check.txt \
        && [ "$(grep -cE "^  number (stored as text|used as a name) +0$" nirf_data/accuracy/values_check.txt)" -eq 2 ] \
        || stop "check/check_values.py: numbers stored as text or used as names: parser bug (nirf_data/accuracy/values_check.csv)"
      bad=$(grep -E "^  (number|text)_not_in_pdf" nirf_data/accuracy/summary.txt | awk '{s+=$2} END {print s+0}')
      [ "$bad" -eq 0 ] || stop "$bad values not found in their PDF: parser bug (MAINTENANCE.md §4.3)"
      dis=$(for f in nirf_data/accuracy/c_disagree.csv nirf_data/accuracy/c2_disagree.csv nirf_data/accuracy/c3_disagree.csv; do tail -n +2 "$f"; done | wc -l)
      unc=$(for f in nirf_data/accuracy/c_unchecked.csv nirf_data/accuracy/c2_unchecked.csv nirf_data/accuracy/c3_unchecked.csv; do tail -n +2 "$f"; done | wc -l)
      ver=$(grep "^verification:" "$LOG" | tail -1)
      echo "second reading: $dis disagreements, $unc unplaced (hand-checked ones are listed but already resolved)" | tee -a "$LOG"
      echo "$ver" | grep -qE "single-read|DISAGREEMENT|not checked" \
        && stop "not fully verified ($ver). Resolve nirf_data/accuracy/c*_disagree.csv and c*_unchecked.csv rows (MAINTENANCE.md §4.3), then '--from checks'"
      echo "fully verified: $ver" | tee -a "$LOG"
    fi
    ;;

  proof)
    if [ $PROOF -eq 1 ]; then
      run python3 check/check_overwrites.py --jobs 8
      run python3 check/test_checkers.py
      if [ $DRY -eq 0 ]; then
        grep -E "^  value->different +0 " "$LOG" >/dev/null || stop "check/check_overwrites.py found overwritten values"
        tail -20 "$LOG" | grep -E "^TOTAL" | awk '{split($3,a,"/"); exit !(a[1]==a[2])}' \
          || stop "check/test_checkers.py missed planted errors: the checker is weaker than it should be"
      fi
    else
      echo "skipped (add --proof after any change to build/parse_nirf.py or check/check_second_extraction.py)" | tee -a "$LOG"
    fi
    ;;

  missing)
    run python3 build/build_missing.py
    echo "DONE. Next, by hand: AISHE refresh + maintain/diff_institutions.py (§6), check/check_source_changes.py (§5)," \
         "changelog and release (§7)." | tee -a "$LOG"
    ;;
  esac
done
