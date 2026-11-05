#!/usr/bin/env bash
# Paper A experiments, in protocol order. See realworld/whowhen/PAPER-A.md.
#
#   bash realworld/run_paper_a.sh check     # no API calls: reproduce S3, count missing answers
#   bash realworld/run_paper_a.sh ww        # Who&When runs (Sonnet 5.5): S5, S2, S4, S6, S5 runs 2-5
#   bash realworld/run_paper_a.sh ww-haiku  # Who&When, Haiku 5.5: S2 and S5
#   bash realworld/run_paper_a.sh tau       # τ-bench (Sonnet 5.5): S3, S5, S2, S4, S6 on dev+test, S5 runs 2-5 on test
#   bash realworld/run_paper_a.sh analyse   # tables, tests, S7 votes, S8 rule -> realworld/data/paper-a/results.md
#
# Answers are cached per setting and run, so an interrupted step can simply be started again.
set -euo pipefail
cd "$(dirname "$0")/.."
OUT=realworld/data/paper-a
mkdir -p "$OUT"
SON=anthropic:claude-sonnet-5-5
HAI=anthropic:claude-haiku-5-5
WW="${PYTHON:-python3} realworld/whowhen/score.py"
TAU="${PYTHON:-python3} realworld/score.py"

need_key() { [ -n "${ANTHROPIC_API_KEY:-}" ] || { echo "set ANTHROPIC_API_KEY first"; exit 1; }; }
frozen() {  # refuse to spend money on an uncommitted tree; record the commit for the paper
  if [ -n "$(git -c core.fileMode=false status --porcelain -- server sdk realworld/*.py realworld/whowhen/*.py realworld/analysis)" ]; then
    echo "commit the code first (protocol: one frozen commit for all new runs)"; exit 1; fi
  git rev-parse HEAD > "$OUT/commit.txt"; echo "frozen commit: $(cat "$OUT/commit.txt")"
}

case "${1:-}" in
check)
  $WW --judge $SON --offline --nogt-only --csv "$OUT/ww-S3.csv" | tail -3
  $WW --judge $HAI --offline --nogt-only --setting S3-haiku --csv "$OUT/ww-S3-haiku.csv" | tail -3
  for a in "--weak 1.01" "--weak 0.9" "--mode alone" "--mode rerank"; do
    echo "== Who&When $a"; $WW --judge $SON --offline --nogt-only $a | tail -1; done
  for s in dev test; do echo "== τ-bench $s, S5"; $TAU --split $s --judge $SON --weak 1.01 --offline | head -1; done
  ;;
ww)
  need_key; frozen
  $WW --judge $SON --weak 1.01 --csv "$OUT/ww-S5.csv"                    # run 1, also with ground truth (appendix)
  $WW --judge $SON --nogt-only --mode alone  --csv "$OUT/ww-S2.csv"
  $WW --judge $SON --nogt-only --weak 0.9    --csv "$OUT/ww-S4.csv"
  $WW --judge $SON --nogt-only --mode rerank --csv "$OUT/ww-S6.csv"
  for r in 2 3 4 5; do $WW --judge $SON --nogt-only --weak 1.01 --run $r --csv "$OUT/ww-S5-run$r.csv"; done
  ;;
ww-haiku)
  need_key; frozen
  $WW --judge $HAI --nogt-only --weak 1.01   --setting S5-haiku --csv "$OUT/ww-S5-haiku.csv"
  $WW --judge $HAI --nogt-only --mode alone  --setting S2-haiku --csv "$OUT/ww-S2-haiku.csv"
  ;;
tau)
  need_key; frozen
  echo "cost check: 20 dev runs first"; $TAU --split dev --judge $SON --weak 1.01 --limit 20 | head -1
  echo "look at realworld/data/judge-calls-*.jsonl for tokens, then press Enter to continue (Ctrl-C to stop)"; read -r _
  for s in dev test; do
    $TAU --split $s --judge $SON              --csv "$OUT/tau-$s-S3.csv"   # gate 0.8 (re-run on the frozen engine)
    $TAU --split $s --judge $SON --weak 1.01  --csv "$OUT/tau-$s-S5.csv"   # reuses the S3 answers, asks the rest
    $TAU --split $s --judge $SON --mode alone --csv "$OUT/tau-$s-S2.csv"
    $TAU --split $s --judge $SON --weak 0.9   --csv "$OUT/tau-$s-S4.csv"
    $TAU --split $s --judge $SON --mode rerank --csv "$OUT/tau-$s-S6.csv"
  done
  for r in 2 3 4 5; do $TAU --split test --judge $SON --weak 1.01 --run $r --csv "$OUT/tau-test-S5-run$r.csv"; done
  ;;
analyse|analyze)
  ${PYTHON:-python3} realworld/analysis/paper_a.py --csv "$OUT"/*.csv --split realworld/whowhen/split-20261104.json \
    --md "$OUT/results.md" --json "$OUT/results.json" > /dev/null
  echo "wrote $OUT/results.md"
  ;;
*) sed -n 2,11p "$0"; exit 1 ;;
esac
