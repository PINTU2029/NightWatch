# NightWatch

**An AI on-call engineer.** When production breaks, NightWatch notices, investigates with real tools, explains what happened and why, and proposes one fix. A human approves it. Then it checks that the fix worked.

![A diagnosed incident](docs/images/diagnosed.png)

The repo includes a small online shop with real traffic and 20 real ways to break it. Nothing is faked: "Slow the database" runs a migration that drops an index on a million-row table, and "Leak memory" deploys code that stops evicting its cache.

## Run it

You need Docker. No API key is required.

```bash
cp .env.example .env
docker compose up --build
```

Open http://localhost:3000, wait until it says **All quiet**, and press a **Break it** button.

To let an LLM investigate instead of the built-in rules engine, put a key in `.env` and run `docker compose up -d` again:

| Provider | Settings |
|---|---|
| Claude | `ANTHROPIC_API_KEY` |
| Gemini | `OPENAI_API_KEY`, `OPENAI_BASE_URL=https://generativelanguage.googleapis.com/v1beta/openai`, `NW_LLM_MODEL=gemini-3.5-flash-lite` |
| OpenAI, Groq, OpenRouter, ... | `OPENAI_API_KEY`, `OPENAI_BASE_URL`, `NW_LLM_MODEL` |

Check the key first with `docker compose run --rm nightwatch python -m nightwatch.check_llm`.

## How it works

```mermaid
flowchart LR
  L[Load generator] --> S[Demo shop<br/>FastAPI + Postgres]
  S --> P[Payment provider<br/>mock]
  S -- "/metrics every 2s" --> C[Collector]
  S -- logs, deploys --> DB[(Postgres<br/>+ pgvector)]
  C --> DB
  C --> D[Detector<br/>median + MAD]
  D -- opens incident --> A[Investigator agent]
  A -- 12 read-only tools --> DB
  A -- read-only login --> S
  A --> R[Grounded report]
  R --> H{Human approves}
  H -- one allowlisted action --> S
  H --> AU[Hash-chained audit log]
  R --> UI[Next.js dashboard, Slack]
```

1. **Collect.** Prometheus metrics are scraped every 2 seconds. Percentiles come from histogram deltas, using the same interpolation as PromQL.
2. **Detect.** Each signal is compared with its own healthy baseline using the median and MAD. The baseline stops learning during an incident, so failure never becomes normal.
3. **Investigate.** The agent runs a tool loop: metrics, logs, deploys, diffs, source code, query plans, database locks, disk, traffic, payment health and runbooks.
4. **Report.** Every piece of evidence must cite a tool call the agent really made, and a rollback target must have appeared in a tool result. Reports that fail this check are sent back.
5. **Approve.** The action runs only after a person approves it. It is read from the stored report, never from the browser.
6. **Verify and learn.** The incident closes only when the signals are normal again. The postmortem is built from recorded facts, and the incident joins the knowledge base.

## Safety

- The agent has no tool that changes anything. Its database login cannot write, and that is enforced by Postgres, not by a prompt.
- Six actions exist, plus "hand over to a human". There is no shell and no free-form command.
- Logs, code and commit messages are treated as untrusted data. Secrets are redacted before they are stored or shown to a model.
- The audit log is append-only and hash-chained, so editing an old entry is detectable.
- If the model is down, slow or keeps failing the evidence check, NightWatch falls back to rules or hands over to a human.

## Benchmark

The benchmark breaks the running shop in 20 ways, one after another. A diagnosis counts only if the **cause**, the **exact deploy to blame** and the **action** are all right. Then the approved fix has to bring the signals back to normal. Eight scenarios include innocent deploys as red herrings before the failure, and two include them after it.

| Investigator | Correct | Recovered after the fix | Median time to notice | Median time to diagnose |
|---|---|---|---|---|
| **Gemini 3.5 Flash-Lite** | **19/20** | 19 of 19 | 6.2s | 25.5s |
| Built-in rules engine | 20/20 | 20 of 20 | 6.0s | 8.3s |

**The one miss** was the lock scenario. Gemini named the right cause, an idle transaction from `inventory-sync`, but handed over to a human instead of proposing to end that session. The scoring is strict, so it counts as wrong.

**How to read these numbers.**

- Each row is one run on my own demo shop, not a claim about production systems.
- The rules engine was written with these 20 failures in mind and was corrected after its misses (the first run scored 15/20, a later one 19/20). It is a baseline, not a fair rival.
- During the benchmark NightWatch does not store finished incidents, and the database is wiped first, so the model cannot look up earlier answers.
- About 4 seconds of every diagnosis is a deliberate wait for related alerts. The two rows were measured on different machines.

<details><summary>All 20 scenarios</summary>

| Failure | Gemini | Gemini diagnosed in | Rules diagnosed in |
|---|---|---|---|
| Orders index dropped by a migration | Correct | 25.9s | 9.0s |
| Product cache never evicts | Correct | 16.6s | 7.5s |
| Unknown coupon crashes pricing | Correct | 17.2s | 8.3s |
| Payment provider returns 503 | Correct | 38.6s | 9.0s |
| Backup job fills the disk | Correct | 24.2s | 6.8s |
| N+1 queries in order history | Correct | 21.4s | 9.0s |
| Checkout leaks a DB connection when out of stock | Correct | 27.9s | 8.3s |
| Payment timeout set below real latency | Correct | 25.0s | 9.0s |
| Payment endpoint path is wrong | Correct | 40.6s | 9.0s |
| Cast on indexed column disables the index | Correct | 46.0s | 9.0s |
| Brute-force promo search blocks the event loop | Correct | 18.8s | 8.3s |
| time.sleep inside an async handler | Correct | 28.0s | 8.2s |
| Checkout rejects single-item carts | Correct | 24.6s | 9.0s |
| Debug logging fills the disk | Correct | 22.3s | 7.6s |
| Migration renames a column the code still reads | Correct | 23.9s | 8.3s |
| Leading-wildcard search scans every product | Correct | 30.5s | 8.3s |
| Dropped index with two innocent deploys after it | Correct | 42.3s | 10.4s |
| Payment provider is slow | Correct | 27.0s | 9.0s |
| Idle transaction holds a table lock | Right cause, but escalated instead of acting | 25.2s | 7.2s |
| One client floods search | Correct | 26.6s | 6.9s |

</details>

Run it yourself (20 to 30 minutes):

```bash
docker compose down -v && docker compose up -d
docker compose --profile bench run --rm bench
```

## Project layout

| Path | What is inside |
|---|---|
| `shop/` | Demo shop, payment mock, load generator, deploy system, the 20 failures (`shop/shop/faults.py`) |
| `core/nightwatch/` | Collector, detector, incident lifecycle, audit log, knowledge search, API |
| `core/nightwatch/agent/` | Agent loop, tools, model adapters, report schema, rules engine |
| `web/` | Next.js dashboard with live updates over SSE |
| `bench/` | Benchmark and results |
| `runbooks/` | Markdown runbooks the agent can search |

## Watch your own service

Post logs to `/ingest/logs` and deploys to `/ingest/deploys`, and point `SHOP_URL` at a service that exposes Prometheus metrics. You will need to map its metric names in `collector.py`, and its actions in `incidents.py`.

## Development

```bash
pip install -r core/requirements-dev.txt
cd core && pytest          # needs Postgres with pgvector on localhost:5432, user and password "nw"
cd web && npm install && npm run dev
```

## Known limits

- One watched service and one incident at a time.
- The shop simulates its disk quota and memory limit inside the app, so a demo can never harm your machine. The files and the memory are real.
- The default knowledge search matches words, not meaning. For a semantic model, add `fastembed` to `core/requirements.txt` and set `NW_EMBEDDER=fastembed` for the `nightwatch` service.
- Before putting it on the internet, set `NW_APPROVER_TOKEN` and change every password in `.env`. The Break it buttons stay public on purpose.