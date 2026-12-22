# Runbook: from a fresh clone to a working demo (target ≤ 30 minutes)

For a MacBook (Apple silicon, 16 GB). The times are estimates, dominated by downloads and
the first image build; time your own run and note it in the M6 report. After setup,
nothing here needs the internet.

## 1. Prerequisites (≈10 min, mostly downloads)

| Tool | Why | Install |
|---|---|---|
| OrbStack (or Docker Desktop) | runs the stack | https://orbstack.dev |
| `make`, `git` | commands below | Xcode command line tools: `xcode-select --install` |
| `uv` | Python toolchain for tests and evals | `curl -LsSf https://astral.sh/uv/install.sh \| sh` |
| Ollama | local model runtime on the host (ADR 0002) | https://ollama.com/download |
| Node.js 22 (optional) | only for the browser E2E test | `brew install node` |

Pull the two models (≈3 GB; D17):

```bash
ollama pull qwen3:4b
```

```bash
ollama pull nomic-embed-text
```

Ollama must listen on `127.0.0.1:11434` only (its default). Do not set `OLLAMA_HOST=0.0.0.0`.

## 2. Bring the stack up (≈8 min the first time: image builds)

```bash
git clone https://github.com/aryanxofficial/private-ai-platform.git && cd private-ai-platform
```

```bash
make bootstrap
```

This generates `./var` (gitignored): random secrets, the Keycloak realm with dev users
(passwords printed once and kept in `var/keycloak/users.json`) and the synthetic data.

```bash
make up
```

```bash
make ingest
```

```bash
make trust-ca
```

`make trust-ca` asks for your macOS password to trust the gateway's local certificate
authority; restart the browser afterwards.

## 3. Check it (≈5 min)

Open https://localhost:8443 and sign in as `sales.d03`. Ask "Which SUVs are available
under ₹15 lakh?". You should see a table and a one-line answer that says ex-showroom.

```bash
make test-integration
```

```bash
make audit-verify
```

```bash
make eval-golden
```

`make eval-golden` asks 53 questions end to end and writes a report to
`var/eval/golden-<time>.md`; it exits non-zero if the definition of done is not met.

## 4. Offline check

Turn Wi-Fi off and repeat the question in the browser. Everything runs locally: the
gateway, Keycloak, the API, both databases, the MCP server and Ollama. (Docker image
builds need the internet; a running stack does not.)

## Day to day

| Task | Command |
|---|---|
| Stop / start | `make down` / `make up` |
| Fresh database (keeps secrets) | `make reset && make up && make ingest` |
| Logs | `make logs` |
| Live MCP schema pins vs config | `make mcp-pins` |
| Verify the audit chain | `make audit-verify` |
| Planner routing eval (~2 min) | `make eval-routing` |

## Troubleshooting

| Symptom | Cause and fix |
|---|---|
| Login says invalid credentials | Passwords are per machine. Read them from `var/keycloak/users.json`. |
| Browser warns about the certificate | Run `make trust-ca` and restart the browser. Use `localhost`, not `127.0.0.1`. If the `caddy_data` volume was deleted, a new CA was made: run `make trust-ca` again. |
| Postgres never becomes healthy | Initialisation failed once and was not retried. `make reset && make up`. |
| Answers say the model is unavailable | Ollama is not running, or the models are not pulled (`ollama list`). |
| `make test-integration` refuses to run | The benchmark overlay is up: `make bench-down && make up`. |
| A service tool disappeared | Its MCP schema pin no longer matches: `make mcp-pins`, review, update `mcp_servers.yaml`. |
| Swap pressure, slow answers | Close heavy browser tabs (the M0 runs swapped with Chrome at ~6 GB); see `docs/benchmarks/m0-analysis.md`. |
