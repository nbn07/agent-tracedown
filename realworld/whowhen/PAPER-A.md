# Paper A experiments: when should the judge be asked?

The protocol (settings, splits, metrics, tests) is fixed in the paper's protocol document. This page is the
how-to. Nothing here changes Tracedown's default behaviour: with no new variables set, the judge is asked
exactly as before (gate at 0.8, same prompt), so saved answers stay valid.

## Settings

| ID | What | How |
|---|---|---|
| S0 | rules only | always computed |
| S1 | simple baselines | always computed |
| S2 | judge alone (no rule candidates; its answer is the verdict) | `--mode alone` / `TDN_JUDGE_MODE=alone` |
| S3 | gate at 0.8 (default) | no flag |
| S4 | gate at 0.9 | `--weak 0.9` / `TDN_JUDGE_WEAK=0.9` |
| S5 | always ask | `--weak 1.01` |
| S6 | judge picks one of the rules' top three | `--mode rerank` / `TDN_JUDGE_MODE=rerank` |
| S7 | majority vote over S5 runs 1-3 and 1-5 | built by `realworld/analysis/paper_a.py` |
| S8 | trust rule chosen on dev, scored on test | built by `realworld/analysis/paper_a.py` |

`--run N` (N > 1) makes an independent repeat: it never reuses saved answers. `--offline` never calls a
model and reports how many answers are missing. `--csv` writes one row per (run, system).
Each judge call is logged to `realworld/data/judge-calls-*.jsonl` (model, request id, tokens, latency,
prompt hash); set `TDN_JUDGE_LOG` to choose the file.

## Order

1. `python realworld/whowhen/make_split.py` (already done: `split-20261104.json`). Commit it with the code.
2. `bash realworld/run_paper_a.sh check` (free): reproduces S3 from saved answers and counts the calls.
3. `export ANTHROPIC_API_KEY=...` then `bash realworld/run_paper_a.sh ww` (refuses to run on uncommitted code).
4. Optional: `ww-haiku`, then `tau` (stops after 20 runs so you can check the cost).
5. `bash realworld/run_paper_a.sh analyse` -> `realworld/data/paper-a/results.md`.

## Calls needed (counted offline on 2026-11-04)

| Setting | Who&When (184 logs, without ground truth) |
|---|---|
| S3 gate 0.8 | 0 (all 71 answers saved) |
| S4 gate 0.9 | 3 |
| S5 always, run 1 | 113 (+184 for the with-ground-truth appendix) |
| S2 judge alone | 184 |
| S6 rerank | 184 |
| S5 runs 2-5 | 4 x 184 = 736 |

Average prompt size: Who&When 1.6k tokens (algorithm-generated) and 5.3k (hand-crafted); τ-bench dev 1.7k and
test 2.4k (estimated as characters / 4). The judge may also spend up to 4,000 output tokens thinking.
