# Benchmarks

Tracedown publishes how often it finds the right step on public benchmarks, including where simple baselines do as well or better. Every script and saved judge answer is in the repository, so anyone can re-score without an API key.

## Who&When

[Who&When](https://github.com/nbn07/agent-tracedown/blob/main/realworld/whowhen/README.md) (ICML 2025) asks which step caused each of 184 failed multi-agent runs, labelled by people. Exact match, one run, no tuning on this data. The two numbers are the algorithm-generated and hand-crafted sets.

| Right step | First guess | In top three |
|---|---|---|
| **Tracedown with a Claude Sonnet 5.5 judge** | **42.9% · 24.1%** | **58.7% · 36.2%** |
| Tracedown with a Claude Haiku 5.5 judge (cheaper) | 36.5% · 20.7% | 50.8% · 32.8% |
| Tracedown, rules only | 21.4% · 19.0% | 33.3% · 31.0% |
| Baseline: first failure-looking output | 23.0% · 15.5% | – |
| Baseline: random step | 12.0% · 4.2% | 36.0% · 12.5% |
| Best GPT-4o method in the paper | 16.6% · 8.8% | – |

The first guess is wrong more often than it is right. On the algorithm-generated set, rules alone are no better than a random pick within the top three; the judge is what lifts it.

A stronger judge helps most on the algorithm-generated set. On the hand-crafted set the rules answer confidently in most logs, so the judge is rarely asked; that is the next thing to improve.

Scored the strict way some papers use (agent and step both right, all 184 runs), Tracedown reaches 36.4% with a Claude Sonnet 5.5 judge and 31.5% with Claude Haiku 5.5, and AgentDebugX with Qwen 3.5 9B reaches 28.8%. The models differ, so this compares setups, not methods.

## τ-bench

On 499 failed τ-bench customer-service runs (held-out test split, labels derived mechanically), rules only:

| | First guess | In top three |
|---|---|---|
| Tracedown | 74% | 81% |
| Baseline: blame the first database change | 74% | 74% |

Tracedown's first guess ties the simple rule. Before a fix found on the development split, it lost 68% to 74%. A second AI's check of the labels agreed with them only about half the time, so treat these numbers as approximate. The protocol and every change are in [LABELING.md](https://github.com/nbn07/agent-tracedown/blob/main/realworld/LABELING.md).

The judge does not help here. In the [judge-gate study](https://arxiv.org/abs/2612.08485), rules alone got 73.6% of the 383 test runs right on the first guess, and all five runs with the judge scored lower (68.9% to 73.1%). On τ-bench the rule score is low on almost every run, so the default gate asks the judge nearly every time (380 of 383 runs) without gaining anything.

## When the judge helps

The same study compared nine rules for when to ask the judge. What it found, in short:

- **Asking only when the rules are unsure (the default, rule score below 0.8)** doubles first-guess accuracy on Who&When's algorithm-generated runs (21.4% to 42.9%) at 0.52 judge calls per run, but helps hand-crafted runs much less (19.0% to 24.1%).
- **Asking on every run** adds 2.4 to 4.0 points for 1.9 times the calls, which was not significant.
- **Thresholds from 0.7 to 0.9** pick almost the same runs, so the exact value matters little.
- **Where the judge helps** is in short logs and at one rule score (0.50). The two overlap, so the study cannot say which one matters.
- **On TraceElephant** (106 runs) the gate lifts first-guess accuracy from 8.5% to 24.9%, but not measurably on its SWE-Agent runs.
- **Long logs are cut**: the judge reads only the first 120 steps, and 20 of the 58 hand-crafted Who&When logs are longer than that.

Before you rely on the judge for your own agents, label a few dozen of your failed runs and score rules-only against rules-plus-judge on them. A gate that works on one benchmark may be tracking log length rather than the rule score, and it may not carry over. The saved answers and scripts behind these numbers are in the [replication package](https://doi.org/10.5281/zenodo.24850941).

## Help make these numbers better

If Tracedown blames the wrong step on one of your runs, please [report it](https://github.com/nbn07/agent-tracedown/issues/new?template=wrong-diagnosis.yml). Every report becomes a test case for later versions.
