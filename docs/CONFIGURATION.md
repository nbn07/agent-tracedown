# Configuration

Every setting is an environment variable prefixed `TDN_`. The same variables work for `tracedown-server`, `tracedown-worker`, Docker Compose and the Helm chart (see [DEPLOYMENT.md](DEPLOYMENT.md) for how the chart sets them).

| Variable | Purpose |
|---|---|
| `TDN_DB` | SQLite path for metadata (single-process setups) |
| `TDN_DATABASE_URL` | Postgres for metadata, e.g. `postgresql://user:pass@host/tracedown` (`TDN_DATABASE_POOL` connections per process) |
| `TDN_REDIS_URL` | Redis: shared read cache, live feed across replicas, ingest rate limits (`TDN_CACHE_TTL`, `TDN_INGEST_RATE_LIMIT`) |
| `TDN_API_KEYS` | Bootstrap owner keys (comma-separated). Without keys, users or this, the server runs open (dev): no login, writes accepted only from its own pages, and a `tracedown up` on localhost answers only to local host names. Keys and users can only be created once an owner key or SSO is set up |
| `TDN_ALLOWED_HOSTS` | Extra host names an open `tracedown up` on localhost answers to (comma-separated; `*` for any) |
| `TDN_MAX_BODY_MB`, `TDN_MAX_SPANS_PER_REQUEST` | Ingest limits (default 20 MB per request, 10,000 spans per batch) |
| `TDN_AUTH=required` | Refuse open mode even on a fresh install |
| `TDN_JUDGE` | Optional LLM judge, e.g. `anthropic:claude-sonnet-5-5` (most accurate on Who&When so far), `anthropic:claude-haiku-5-5` (cheaper) or `openai:gpt-5.4-mini` (uses `ANTHROPIC_API_KEY` / `OPENAI_API_KEY`). For OpenAI-compatible servers such as vLLM or Ollama, also set `OPENAI_BASE_URL` |
| `TDN_JUDGE_WEAK` | Gate threshold for the judge (default `0.8`): it is asked only when a run failed and the best rule finding scores below this. `0` never asks, `1.01` asks on every failed run. The [judge-gate study](https://arxiv.org/abs/2612.08485) found that any value from 0.7 to 0.9 picks almost the same runs, so the default is a sensible start; see [Benchmarks](benchmarks.md) before changing it |
| `TDN_JUDGE_MODE` | `gate` (default: rules first, judge when they are unsure), `alone` (judge on every failed run, without the rules' candidates; its answer is the verdict) or `rerank` (judge on every failed run, choosing one of the rules' top three steps). Only `gate` is recommended; the other two exist to reproduce the study |
| `TDN_JUDGE_LOG` | Path to a file; one JSON line is appended per judge call (provider, model, request id, token counts, latency, SHA-256 of the prompt, never the prompt itself). Use it to measure cost and how often the judge is asked |
| `TDN_OIDC_ISSUER`, `_CLIENT_ID`, `_CLIENT_SECRET`, `_REDIRECT_URI`, `_ROLE_MAP`, `_ALLOWED_DOMAINS` | Single sign-on |
| `TDN_SESSION_SECRET` | Signs SSO session cookies (set it in production) |
| `TDN_CLICKHOUSE` | ClickHouse URL, or JSON router config for multi-cluster |
| `TDN_KAFKA_BOOTSTRAP` | Ingest through Kafka/Redpanda; run `tracedown-worker`. The topic is created if missing (`TDN_KAFKA_PARTITIONS`, default 12) |
| `TDN_OTLP_FORWARD`, `TDN_OTLP_HEADERS` | Forward finished runs to an OTLP endpoint |
| `TDN_PRICES` | Extra or corrected model prices, USD per million tokens, as JSON or a path to a JSON file: `{"model": {"input": .., "output": ..}}`. Current Anthropic, OpenAI and Google models are priced out of the box ([sources](https://github.com/nbn07/agent-tracedown/blob/main/server/tracedown_server/pricing.py)) |
| `TDN_DRIFT_MIN_RUNS` | Runs per cohort before a drift report (default 20) |
| `TDN_PUBLIC_URL` | Used in notification links and the cookie `secure` flag |



## Command-line options

`tracedown-server --help`, `tracedown-worker --help` and `tracedown-import --help` list the flags.
