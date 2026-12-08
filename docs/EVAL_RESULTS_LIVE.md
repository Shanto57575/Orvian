# Orvian eval results: live (Gemini)

**Status: not run yet.** The live run needs a `GEMINI_API_KEY` (chat) and an
`OPENAI_API_KEY` (the single embedding model), and neither key was available where this
file was generated. No live numbers are claimed anywhere until this file is regenerated.

Generate it from `backend/` (34 cases per orchestrator, 6 s between cases for the free tier):

```bash
uv run python -m scripts.run_evals --live --provider gemini --orchestrator both \
    --pause 6 --markdown ../docs/EVAL_RESULTS_LIVE.md --output-json eval_live.json
```

The command overwrites this file with the summary table (correct answers, citation accuracy,
correct refusals, over-refusals, p50/p95 latency, estimated cost) for the original loop and
the LangGraph port, plus per-case results. The deterministic replay of all 36 cases is in
[EVAL_RESULTS.md](EVAL_RESULTS.md).
