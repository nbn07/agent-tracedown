"""Paper A analysis: every number in the results section, from per-run CSVs only (no API calls).

    python realworld/analysis/paper_a.py --csv out/*.csv --split realworld/whowhen/split-20261104.json \
        --md out/paper-a-results.md --json out/paper-a-results.json

Input rows come from ``realworld/whowhen/score.py --csv`` and ``realworld/score.py --csv``.
Settings: S0 rules, S1 baselines, S2 judge alone, S3 gate 0.8, S4 gate 0.9, S5 always ask
(S5-run2..S5-run5 = repeats), S6 rerank. Built here: S7 votes (k = 3, 5) and S8 trust rule.
Statistics (fixed in the protocol): percentile bootstrap, 10,000 resamples, seed 20261104;
exact McNemar (two-sided) on paired runs; Holm correction per test set over C1-C6.
Only the "without ground truth" rows (ground_truth = 0) enter the main tables.
"""
from __future__ import annotations

import argparse
import csv
import json
import math
import random
from collections import Counter, defaultdict
from typing import Dict, List, Optional, Tuple

SEED, B = 20261104, 10000
COMPARISONS = [("C1", "S3", "S0"), ("C2", "S5", "S3"), ("C3", "S5", "S2"),
               ("C4", "S6", "S5"), ("C5", "S7k5", "S5"), ("C6", "S8", "best-dev")]  # (id, B, A): is B better than A?
FIXED = ["S0", "S2", "S3", "S4", "S5", "S6", "S7k3", "S7k5"]


# ----------------------------------------------------------------------------- loading

def label(r: Dict[str, str]) -> str:
    return r["setting"] if r["setting"] != "S1" else "S1 " + r["system"].replace("baseline: ", "")


def load(paths: List[str]) -> Dict[str, Dict[str, Dict[str, dict]]]:
    """data[setting][subset][case_id] = row (ground_truth = 0 only; first file wins on duplicates)."""
    data: Dict[str, Dict[str, Dict[str, dict]]] = defaultdict(lambda: defaultdict(dict))
    for p in paths:
        for r in csv.DictReader(open(p)):
            if r.get("ground_truth", "0") not in ("0", "") or r.get("label_step", "") == "":
                continue  # main tables: without ground truth, and only runs with a single labelled step
            d = data[label(r)][r["subset"]]
            d.setdefault(r["case_id"], r)
    return data


def ok(r: dict, k: str = "step_ok") -> int:
    return int(r.get(k) or 0)


# ----------------------------------------------------------------------------- statistics

def boot_ci(xs: List[int], seed: int = SEED) -> Tuple[float, float]:
    if not xs:
        return (float("nan"), float("nan"))
    rng, n = random.Random(seed), len(xs)
    means = sorted(sum(xs[rng.randrange(n)] for _ in range(n)) / n for _ in range(B))
    return 100 * means[int(0.025 * B)], 100 * means[int(0.975 * B) - 1]


def paired_ci(a: List[int], b: List[int], seed: int = SEED) -> Tuple[float, float]:
    rng, n = random.Random(seed), len(a)
    diffs = []
    for _ in range(B):
        idx = [rng.randrange(n) for _ in range(n)]
        diffs.append(sum(b[i] - a[i] for i in idx) / n)
    diffs.sort()
    return 100 * diffs[int(0.025 * B)], 100 * diffs[int(0.975 * B) - 1]


def mcnemar_exact(b: int, c: int) -> float:
    """Two-sided exact McNemar: binomial test on the discordant pairs."""
    n = b + c
    if n == 0:
        return 1.0
    tail = sum(math.comb(n, i) for i in range(min(b, c) + 1)) / 2 ** n
    return min(1.0, 2 * tail)


def holm(ps: Dict[str, float]) -> Dict[str, float]:
    order = sorted(ps, key=ps.get)
    out, running = {}, 0.0
    for i, k in enumerate(order):
        running = max(running, min(1.0, (len(order) - i) * ps[k]))
        out[k] = running
    return out


def fmt_rate(xs: List[int]) -> str:
    if not xs:
        return "-"
    lo, hi = boot_ci(xs)
    return f"{sum(xs)}/{len(xs)} = {100 * sum(xs) / len(xs):.1f} [{lo:.1f}, {hi:.1f}]"


# ----------------------------------------------------------------------------- derived settings

def _rules_order(r: dict) -> List[str]:
    return [s for s in (r.get("rules_top3_steps") or "").split(";") if s != ""]


def votes(data, runs: List[str], name: str) -> None:
    """Majority step over independent S5 runs; ties -> step the rules ranked higher, then earliest."""
    if not all(r in data for r in runs):
        return
    for subset in data[runs[0]]:
        for cid, r0 in data[runs[0]][subset].items():
            rows = [data[r][subset].get(cid) for r in runs]
            if any(x is None for x in rows):
                continue
            cnt = Counter(x["pred_step"] for x in rows)
            rules = _rules_order(r0)
            rank = lambda s: (-cnt[s], rules.index(s) if s in rules else 99, int(s) if s.lstrip("-").isdigit() else 10**6)
            ordered = sorted(cnt, key=rank)
            step = ordered[0]
            agent = next(x["pred_agent"] for x in rows if x["pred_step"] == step)
            lab = r0["label_step"]
            data[name][subset][cid] = dict(r0, setting=name, pred_step=step, pred_agent=agent,
                                           step_ok=int(step == lab), agent_ok=int(agent == r0["label_agent"]),
                                           step3_ok=int(lab in ordered[:3]), top3_steps=";".join(ordered[:3]))


def trust_rules() -> Dict[str, callable]:
    """The S8 candidates fixed in the protocol. Each returns True when the judge is trusted."""
    rules = {"in-top3": lambda r: r["judge_step"] in _rules_order(r)}
    for t in (0.6, 0.7, 0.8, 0.9):
        rules[f"score<{t}"] = lambda r, t=t: float(r["rules_best_score"] or 0) < t
        rules[f"in-top3&score<{t}"] = lambda r, t=t: r["judge_step"] in _rules_order(r) and float(r["rules_best_score"] or 0) < t
    rules["conf>=0.7"] = lambda r: float(r["judge_confidence"] or 0) >= 0.7
    return rules


def apply_rule(rule, s5: dict, s0: dict) -> dict:
    trust = s5.get("judge_answered") == "1" and s5.get("judge_step", "") != "" and rule(s5)
    if not trust:
        return dict(s0)
    lab = s0["label_step"]
    top3 = [s5["judge_step"]] + [s for s in _rules_order(s0) if s != s5["judge_step"]][:2]
    return dict(s0, pred_step=s5["judge_step"], pred_agent=s5.get("judge_agent", ""),
                step_ok=int(s5["judge_step"] == lab), agent_ok=int(s5.get("judge_agent", "") == s0["label_agent"]),
                step3_ok=int(lab in top3))


def choose_s8(data, split: Optional[dict]) -> Optional[dict]:
    """Pick the trust rule on development data only; score it once on the test halves (and τ-bench test)."""
    if "S5" not in data or "S0" not in data:
        return None
    dev_ids = {s: set(v["dev"]) for s, v in (split or {}).get("split", {}).items()}
    test_ids = {s: set(v["test"]) for s, v in (split or {}).get("split", {}).items()}
    dev_subsets = [s for s in data["S5"] if s in dev_ids] + [s for s in data["S5"] if s == "tau-dev"]
    if not dev_subsets:
        return None
    report = {}
    for name, rule in trust_rules().items():
        k = n = 0
        for s in dev_subsets:
            for cid, r5 in data["S5"][s].items():
                if s in dev_ids and cid not in dev_ids[s]:
                    continue
                r0 = data["S0"][s].get(cid)
                if r0 is None:
                    continue
                k += ok(apply_rule(rule, r5, r0))
                n += 1
        report[name] = (k, n)
    best = max(report, key=lambda x: (report[x][0], -list(report).index(x)))
    rule = trust_rules()[best]
    for s in data["S5"]:
        if s == "tau-dev":
            continue
        for cid, r5 in data["S5"][s].items():
            if s in test_ids and cid not in test_ids[s]:
                continue
            r0 = data["S0"][s].get(cid)
            if r0 is not None:
                data["S8"][s][cid] = dict(apply_rule(rule, r5, r0), setting="S8")
    # best fixed setting on the same development data, for C6
    fixed = {}
    for st in FIXED:
        if st not in data:
            continue
        k = n = 0
        for s in dev_subsets:
            for cid, r in data[st].get(s, {}).items():
                if s in dev_ids and cid not in dev_ids[s]:
                    continue
                k, n = k + ok(r), n + 1
        if n:
            fixed[st] = k / n
    return {"dev_scores": report, "chosen": best, "best_fixed_on_dev": max(fixed, key=fixed.get) if fixed else None}


# ----------------------------------------------------------------------------- report

def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--csv", nargs="+", required=True)
    ap.add_argument("--split", help="realworld/whowhen/split-20261104.json (needed for S8)")
    ap.add_argument("--md")
    ap.add_argument("--json")
    a = ap.parse_args()
    data = load(a.csv)
    split = json.load(open(a.split)) if a.split else None
    votes(data, ["S5", "S5-run2", "S5-run3"], "S7k3")
    votes(data, ["S5", "S5-run2", "S5-run3", "S5-run4", "S5-run5"], "S7k5")
    s8 = choose_s8(data, split)
    out, md = {"rates": {}, "comparisons": {}, "gate_split": {}, "buckets": {}, "s5_range": {}, "s8": s8}, []
    subsets = sorted({s for st in data.values() for s in st})
    settings = sorted(data, key=lambda x: (x[:2] != "S1", x))

    md.append("## Step@1 (without ground truth): k/n = % [95% bootstrap CI]; step@3 %; agent@1 %\n")
    md.append("| setting | " + " | ".join(subsets) + " |\n|---|" + "---|" * len(subsets))
    for st in settings:
        cells = []
        for s in subsets:
            rows = list(data[st].get(s, {}).values())
            if not rows:
                cells.append("")
                continue
            step = [ok(r) for r in rows]
            s3 = 100 * sum(ok(r, "step3_ok") for r in rows) / len(rows)
            ag = [ok(r, "agent_ok") for r in rows if r.get("agent_ok", "") != ""]
            out["rates"].setdefault(st, {})[s] = {"k": sum(step), "n": len(step), "ci": boot_ci(step),
                                                   "step3": s3, "agent": 100 * sum(ag) / len(ag) if ag else None}
            cells.append(f"{fmt_rate(step)}; {s3:.1f}" + (f"; {100 * sum(ag) / len(ag):.1f}" if ag else ""))
        md.append(f"| {st} | " + " | ".join(cells) + " |")
    ww = [s for s in subsets if s in ("algorithm", "hand")]
    if len(ww) == 2:
        md.append("\n**Strict (agent and step), all Who&When runs:** " + ", ".join(
            f"{st} {100 * sum(ok(r) * ok(r, 'agent_ok') for s in ww for r in data[st][s].values()) / sum(len(data[st][s]) for s in ww):.1f}%"
            for st in settings if all(data[st].get(s) for s in ww)))

    md.append("\n## Paired comparisons (exact McNemar, Holm per test set)\n")
    md.append("| test set | id | B vs A | n | B better / A better | diff (B-A) [95% paired CI] | p | p (Holm) |\n|---|---|---|---|---|---|---|---|")
    for s in subsets:
        test_only = s in ((split or {}).get("split", {}))
        ps, rows_out = {}, {}
        for cid_, bst, ast in COMPARISONS:
            if ast == "best-dev":
                ast = (s8 or {}).get("best_fixed_on_dev")
            if not ast or bst not in data or ast not in data or s not in data[bst] or s not in data[ast]:
                continue
            ids = sorted(set(data[bst][s]) & set(data[ast][s]))
            if cid_ == "C6" and test_only:
                ids = [i for i in ids if i in set(split["split"][s]["test"])]
            if not ids:
                continue
            av, bv = [ok(data[ast][s][i]) for i in ids], [ok(data[bst][s][i]) for i in ids]
            nb = sum(1 for x, y in zip(av, bv) if y and not x)
            na = sum(1 for x, y in zip(av, bv) if x and not y)
            ps[cid_] = mcnemar_exact(na, nb)
            lo, hi = paired_ci(av, bv)
            rows_out[cid_] = {"b": bst, "a": ast, "n": len(ids), "b_better": nb, "a_better": na,
                              "diff": 100 * (sum(bv) - sum(av)) / len(ids), "ci": (lo, hi), "p": ps[cid_]}
        adj = holm(ps)
        for k, v in rows_out.items():
            v["p_holm"] = adj[k]
            md.append(f"| {s} | {k} | {v['b']} vs {v['a']} | {v['n']} | {v['b_better']} / {v['a_better']} | "
                      f"{v['diff']:+.1f} [{v['ci'][0]:+.1f}, {v['ci'][1]:+.1f}] | {v['p']:.2g} | {v['p_holm']:.2g} |")
        out["comparisons"][s] = rows_out

    if "S3" in data:
        md.append("\n## Runs split by the default gate (S3 judge asked or not): step@1 k/n\n")
        cols = [st for st in ["S0", "S2", "S3", "S4", "S5", "S6", "S7k5"] if st in data]
        md.append("| subset | S3 asked? | n | " + " | ".join(cols) + " |\n|---|---|---|" + "---|" * len(cols))
        for s in subsets:
            for asked in ("1", "0"):
                ids = [c for c, r in data["S3"].get(s, {}).items() if r.get("judge_asked") == asked]
                if not ids:
                    continue
                cells = []
                for st in cols:
                    xs = [ok(data[st][s][i]) for i in ids if i in data[st].get(s, {})]
                    cells.append(f"{sum(xs)}/{len(xs)} = {100 * sum(xs) / len(xs):.1f}" if xs else "")
                    out["gate_split"].setdefault(s, {}).setdefault(asked, {})[st] = (sum(xs), len(xs))
                md.append(f"| {s} | {'yes' if asked == '1' else 'no'} | {len(ids)} | " + " | ".join(cells) + " |")

    runs = [r for r in ["S5", "S5-run2", "S5-run3", "S5-run4", "S5-run5"] if r in data]
    if len(runs) > 1:
        md.append("\n## Run-to-run variation of S5 (step@1 %, min-max over runs)\n")
        for s in subsets:
            vals = [100 * sum(ok(r) for r in data[x][s].values()) / len(data[x][s]) for x in runs if data[x].get(s)]
            if vals:
                out["s5_range"][s] = (min(vals), max(vals))
                md.append(f"- {s}: {min(vals):.1f}-{max(vals):.1f} over {len(vals)} runs")

    md.append("\n## Misses: too early / too late / right agent, wrong step\n")
    md.append("| setting | subset | misses | too early | too late | right agent |\n|---|---|---|---|---|---|")
    for st in settings:
        for s in subsets:
            rows = [r for r in data[st].get(s, {}).values() if not ok(r)]
            if not rows:
                continue
            num = lambda x: int(x) if str(x).lstrip("-").isdigit() else None
            early = sum(1 for r in rows if num(r["pred_step"]) is not None and num(r["label_step"]) is not None
                        and num(r["pred_step"]) < num(r["label_step"]))
            late = sum(1 for r in rows if num(r["pred_step"]) is not None and num(r["label_step"]) is not None
                       and num(r["pred_step"]) > num(r["label_step"]))
            ra = sum(ok(r, "agent_ok") for r in rows if r.get("agent_ok", "") != "")
            out["buckets"].setdefault(st, {})[s] = {"misses": len(rows), "early": early, "late": late, "right_agent": ra}
            md.append(f"| {st} | {s} | {len(rows)} | {early} | {late} | {ra} |")

    if s8:
        md.append(f"\n## S8 trust rule\n\nChosen on development data: **{s8['chosen']}** "
                  f"(best fixed setting on the same data: {s8['best_fixed_on_dev']}).\n")
        md.append("| candidate | dev step@1 |\n|---|---|")
        for k, (c, n) in s8["dev_scores"].items():
            md.append(f"| {k} | {c}/{n} = {100 * c / n:.1f} |" if n else f"| {k} | - |")
    text = "\n".join(md)
    print(text)
    if a.md:
        open(a.md, "w").write("# Paper A results (generated by realworld/analysis/paper_a.py)\n\n" + text + "\n")
    if a.json:
        json.dump(out, open(a.json, "w"), indent=1, default=str)


if __name__ == "__main__":
    main()
