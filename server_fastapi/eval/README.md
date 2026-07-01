# ProcessIQ eval harness

Text-to-SQL evaluation for the Client C chatbot path (invoice/finance
questions over the RECHNUNG data).

## Why a synthetic fixture, not real data

Real Client C invoice data is GDPR-protected and is never committed to git.
`generate_fixture.py` deterministically fabricates a small (~47-row)
`RECHNUNG`-shaped dataset (seeded RNG) with the same columns the real service
uses. Gold SQL written against this fixture exercises the same query
patterns a real question would.

## Two levels

**Level 1 — `--mode sql`** (dependency-free, always runs in CI)
Re-executes each golden item's hand-written `gold_sql` against the fixture
and checks it reproduces the pre-baked `expected` rows. This is a regression
gate on the harness + fixture themselves — e.g. it catches someone changing
`generate_fixture.py` without updating `golden_set.jsonl`. Not a test of any
LLM; it's the safety net the LLM-facing eval stands on.

**Level 2 — `--mode agent`** (needs a reachable Ollama)
`agent_stub.py` asks an LLM to generate SQL from the **question alone** (no
gold SQL given), executes what it produced against the same fixture, and
compares the result to `expected`. This is the real **execution accuracy**
metric — the standard text-to-SQL benchmark metric — for whatever model you
point it at. If no LLM is reachable at `OLLAMA_HOST`, this mode reports 0
results and is skipped rather than failing CI.

```bash
python eval/run_eval.py --mode sql              # CI gate, no LLM needed
OLLAMA_MODEL=llama3.2:3b python eval/run_eval.py --mode agent   # needs `ollama serve`
python eval/run_eval.py --mode all
```

Both modes write a combined `eval/report.md` (per-item pass/fail + accuracy
by category) — attach this to a PR or a portfolio write-up as evidence.

## Extending to the real agent

`agent_stub.py` is intentionally a **small, decoupled reproduction** of the
NL→SQL step — it does not import `chat_v2.py` (avoids pulling in
FastAPI/langchain/pm4py just to run an eval) and it queries the fixture
table directly rather than going through the real
`execute_sql_safe_client_c_csv` (`app/db/query.py`), which executes against
Client C's FastAPI `/finance/sql` endpoint (`CLIENT_C_BI_URL`, default
`http://localhost:8007`).

To eval the **actual production agent** end-to-end instead:
1. Point `generate_sql()` at the running `/chat/v2` SSE endpoint (`httpx`
   streaming POST) instead of calling `ollama.chat` directly.
2. Parse the tool-call SQL out of the stream (or log it server-side and read
   it back) rather than out of a fenced code block.
3. Everything else (fixture, golden set, metrics, report) is unchanged.

## Extending the metrics

`metrics.py` currently does execution-accuracy (row/value comparison with
numeric tolerance) — deliberately dependency-free. To add LLM-as-judge
groundedness/faithfulness or RAG retrieval metrics, bring in:
- [Ragas](https://github.com/explodinggraph/ragas) — RAG-specific metrics
  (faithfulness, context precision/recall, answer relevancy).
- [DeepEval](https://github.com/confident-ai/deepeval) or
  [promptfoo](https://github.com/promptfoo/promptfoo) — pytest-style
  assertions and LLM-judge scoring for the final NL answer, not just the SQL.

## Files

| File | Purpose |
|------|---------|
| `generate_fixture.py` | Deterministically fabricates `fixtures/rechnung_fixture.csv` (synthetic, GDPR-safe) |
| `fixtures/rechnung_fixture.csv` | Generated fixture (committed — regenerate with the script above if changed) |
| `golden_set.jsonl` | 12 `question` → `gold_sql` → `expected` triples across aggregation/filter/group-by categories |
| `db.py` | Loads the fixture into an in-memory SQLite `rechnung` table |
| `metrics.py` | Execution-accuracy comparison + markdown report generation |
| `agent_stub.py` | Minimal Ollama-backed text-to-SQL agent for Level 2 |
| `run_eval.py` | CLI runner: `--mode sql\|agent\|all` |
| `report.md` | Generated on each run (gitignored) |
