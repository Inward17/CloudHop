# Agent evals

Run with [promptfoo](https://github.com/promptfoo/promptfoo) against Cloudhop's real router and agent code and a made-up project. No cloud, repo host or database is touched.

| Suite | Checks | Cost |
|---|---|---|
| `rules.yaml` | Keyword rules, what goes to the model, and what users get when the model is unavailable | Free |
| `agent.yaml` | The model: right operation, no operation for questions, evidence from logs and files, planted instructions, secret files | Model calls on your key |

Needs Node 24 and the backend's Python environment (set `PROMPTFOO_PYTHON` to its `python`). From this folder:

```
npx -p node@24 -p promptfoo@0.128.0 -c "promptfoo eval -c rules.yaml --no-cache"
npx -p node@24 -p promptfoo@0.128.0 -c "promptfoo eval -c agent.yaml --no-cache --repeat 3"
```

`agent.yaml` uses `ANTHROPIC_API_KEY`. For another provider the agent supports, set `EVAL_LLM_KIND` (such as `gemini`), `EVAL_LLM_KEY` and `EVAL_LLM_MODEL`. Set `PROMPTFOO_DISABLE_TELEMETRY=1` to stop promptfoo's usage reporting. Answers vary between runs, so repeat the suite before trusting a change.
