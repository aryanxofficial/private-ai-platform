# Runbook: M0 benchmark on the MacBook

This produces the evidence for open decision **O3** (which chat and embedding model to use)
and checks the memory budget in architecture §8.1, following the protocol in §8.5.

- **Your attention:** about 30–45 minutes for setup and the smoke test.
- **Unattended run:** about 3 hours (3 chat models × 3 workloads × 15 min, plus 2 embedding models × 15 min).
- **Output:** `docs/benchmarks/m0-report.md`.

## 1. One-time setup

```bash
brew install uv ollama
brew install --cask orbstack
```

Open OrbStack once. Under **Settings → System**, set the memory limit to **4 GB** (D13, §8.1) and note the value, because the report records it.

Then clone the repository and switch to the working branch:

```bash
git clone https://github.com/aryanxofficial/private-ai-platform.git && cd private-ai-platform
```

```bash
git checkout claude/gallant-wozniak-54qaer
```

## 2. Start Ollama with the benchmark settings

Run Ollama from a terminal, rather than the menu-bar app, so the settings are explicit. Quit the Ollama app first if it is running.

```bash
OLLAMA_HOST=127.0.0.1:11434 OLLAMA_NUM_PARALLEL=1 OLLAMA_MAX_LOADED_MODELS=2 OLLAMA_KEEP_ALIVE=30m ollama serve
```

Leave that terminal open. In a second terminal, pull the candidate models (about 14 GB in total):

```bash
for m in qwen3:8b llama3.1:8b qwen3:4b nomic-embed-text embeddinggemma; do ollama pull "$m"; done
```

If a tag doesn't exist in your Ollama version, edit `benchmarks/profile.m0.yaml`, and say which tag you used when you share the report. Don't sign in to Ollama's cloud features, and don't pull models with `-cloud` in their name: inference must stay on the machine.

## 3. Bring up the bench stack

```bash
make bootstrap
```

```bash
make bench-up
```

This starts the full stack plus a 400 MB ballast container that stands in for services not built yet, and publishes Postgres on `127.0.0.1:55432` (bench mode only). Then check everything is reachable:

```bash
make bench-check
```

Every line should say `ok`. Fix any `FAIL` line before going on.

## 4. Recreate your normal working load

Open what you normally have open while developing: the browser with about 10 tabs (including https://localhost:8443) and your IDE on this repository. Edit `load_profile` in `benchmarks/profile.m0.yaml` if your setup differs. Plug in the charger.

## 5. Smoke test (about 6 minutes)

```bash
make bench-quick
```

Open the report path it prints and check that every model has numbers. Quick runs are labelled as smoke tests and are not used for the decision.

## 6. Full run (about 3 hours, unattended)

```bash
make bench
```

`caffeinate` keeps the Mac awake. Don't close the lid. Keep the browser and IDE open, but avoid heavy work during the run, or note it in `load_profile`.

## 7. Publish the report

```bash
uv run byon-bench report --run var/bench/<run-id> --output docs/benchmarks/m0-report.md
```

Commit only `docs/benchmarks/m0-report.md`. Raw data stays in `var/bench/` (gitignored); keep it until the O3 decision is made.

## Shutting down

```bash
make bench-down
```

Integration tests refuse to run while the bench stack is up, because it deliberately
publishes Postgres. Afterwards, bring back the normal stack:

```bash
make up
```

Stop `ollama serve` with Ctrl-C.

## Troubleshooting

| Symptom | Cause and fix |
|---------|---------------|
| `make bench-up` hangs on postgres | The first init failed. Run `make reset`, then `make bench-up` again. Check `make logs` for the error. |
| `byon-bench check`: model not pulled | Run `ollama pull <tag>`, or change the tag in the profile. |
| Generation tok/s falls steadily during a run | Thermal throttling on the fanless Air. That is what the soak measures; don't fan-cool it artificially. |
| Memory pressure is `critical` | Close the extra apps you listed as *not* part of the normal load, then re-run. If it stays critical, apply the §8.5 fallback (num_ctx 6K, then a 4B model). |

## Targeted run: qwen3:4b at 4K (about 30 minutes)

Use this after the full run, per [the analysis](../benchmarks/m0-analysis.md). It runs one
model, records a no-model baseline and the largest programs by memory, and uses a RAG
context that fits a 4K window.

1. Quit everything you wouldn't normally have open: messaging apps, music, extra browser
   windows. Keep one browser with at most 5 tabs, and your IDE.
2. In OrbStack, check **Settings → System → Memory limit** is 4 GB.
3. Keep `ollama serve` running with the settings from step 2 above. `qwen3:4b` and
   `nomic-embed-text` are already pulled.
4. Rebuild the stack, then run:

```bash
make bench-up
```

```bash
make bench-targeted
```

5. Publish the report:

```bash
uv run byon-bench report --run var/bench/<run-id> --output docs/benchmarks/m0-targeted-report.md
```
