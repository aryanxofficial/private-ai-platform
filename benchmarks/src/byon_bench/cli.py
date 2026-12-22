"""byon-bench: run the M0 benchmark protocol (architecture §8.5) and build its report.

uv run byon-bench check  --profile benchmarks/profile.m0.yaml
uv run byon-bench run    --profile benchmarks/profile.m0.yaml [--quick]
uv run byon-bench report --run var/bench/<run-id> [--output docs/benchmarks/m0-report.md]
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from collections.abc import Callable
from datetime import UTC, datetime
from functools import partial
from pathlib import Path
from typing import Any

import psycopg

from byon_bench import report, system, workloads
from byon_bench.ollama import OllamaClient
from byon_bench.profile import ChatModel, Profile

ROOT = Path.cwd()


def _db_connect(profile: Profile) -> Callable[[], psycopg.Connection[Any]]:
    db = profile.database
    password = (ROOT / db.password_file).read_text().strip()

    def connect() -> psycopg.Connection[Any]:
        return psycopg.connect(
            host=db.host,
            port=db.port,
            dbname=db.dbname,
            user=db.user,
            password=password,
            connect_timeout=5,
            # The read-only role kills sessions left idle in a transaction for 10 s
            # (idle_in_transaction_session_timeout), which LLM calls easily exceed. That
            # caused the mixed-workload errors in the first M0 run.
            autocommit=True,
        )

    return connect


def context_warnings(profile: Profile) -> list[str]:
    """Ollama silently truncates prompts longer than num_ctx, which would make results
    look better than reality. Catch that before a long run."""
    import random

    from byon_bench.prompts import estimated_tokens, planner_system_prompt, synthesis_messages

    out = []
    large = synthesis_messages("large", random.Random(0), profile.large_context_tokens)  # noqa: S311
    for label, tokens, budget in (
        ("planner prompt", estimated_tokens(planner_system_prompt()) + 50, 256),
        ("large synthesis prompt", sum(estimated_tokens(m["content"]) for m in large), 300),
    ):
        if tokens + budget > profile.num_ctx:
            out.append(
                f"{label} ~{tokens} tokens + {budget} output exceeds num_ctx {profile.num_ctx}"
            )
    return out


def cmd_check(profile: Profile) -> int:
    ok = True
    for warning in context_warnings(profile):
        ok = False
        print(f"FAIL {warning}")
    client = OllamaClient(profile.ollama_url, timeout_s=10)
    try:
        print(f"ollama {client.version()} at {profile.ollama_url}")
    except Exception as exc:
        print(f"FAIL ollama not reachable at {profile.ollama_url}: {type(exc).__name__}")
        return 1
    for name in [m.name for m in profile.chat_models] + profile.embed_models:
        try:
            details = client.show(name).get("details", {})
            print(
                f"ok   model {name}: {details.get('parameter_size')} "
                f"{details.get('quantization_level')}"
            )
        except Exception:
            ok = False
            print(f"FAIL model {name} not pulled (run: ollama pull {name})")
    try:
        with _db_connect(profile)() as conn:
            n = conn.execute("SELECT count(*) FROM inventory.v_available_stock").fetchone()
            print(f"ok   postgres reachable ({n[0] if n else 0} stock rows)")
    except Exception as exc:
        ok = False
        print(
            f"FAIL postgres: {type(exc).__name__} "
            "(is the bench stack up? see docs/runbook/m0-benchmark.md)"
        )
    containers = system.collect_containers()
    print(
        f"{'ok  ' if containers else 'WARN'} containers seen: "
        f"{', '.join(sorted(containers)) or 'none'}"
    )
    if not any("ballast" in c for c in containers):
        print(
            "WARN memory ballast container not running: the run would under-state the M4 footprint"
        )
    return 0 if ok else 1


def cmd_run(profile: Profile, quick: bool, out_root: Path) -> Path:
    run_dir = out_root / datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    run_dir.mkdir(parents=True)
    client = OllamaClient(profile.ollama_url)
    (run_dir / "profile.json").write_text(profile.model_dump_json(indent=2))
    (run_dir / "run.json").write_text(json.dumps({"quick": quick}))
    (run_dir / "env.json").write_text(
        json.dumps(system.environment(client, ROOT), indent=2, default=str)
    )

    def minutes(m: float) -> float:
        return (min(profile.quick_minutes, m) if quick else m) * 60

    for warning in context_warnings(profile):
        print(f"WARNING: {warning}")

    connect = _db_connect(profile)
    with (
        (run_dir / "requests.jsonl").open("a") as req_f,
        (run_dir / "samples.jsonl").open("a") as sample_f,
        (run_dir / "phases.jsonl").open("a") as phase_f,
    ):
        rec = workloads.Recorder(req_f)
        sampler = system.Sampler(sample_f, client, profile.sample_interval_s)
        sampler.start()

        def phase(model: str, workload: str, fn: Callable[[], Any], seconds: float = 1.0) -> None:
            if seconds <= 0:  # workloads with 0 minutes in the profile are skipped
                return
            sampler.phase = f"{model}:{workload}"
            start = time.time()
            print(f"[{datetime.now():%H:%M:%S}] {model}: {workload} ...", flush=True)
            try:
                fn()
            except Exception as exc:
                rec(workload=workload, model=model, error=f"phase_failed:{type(exc).__name__}")
            phase_f.write(
                json.dumps(
                    {"model": model, "workload": workload, "start": start, "end": time.time()}
                )
                + "\n"
            )
            phase_f.flush()

        try:
            embed_default = profile.embed_models[0]
            for name in [m.name for m in profile.chat_models] + profile.embed_models:
                client.unload(name)
            # Memory with the stack and desktop load but no model loaded, so swap and free
            # memory can be attributed to the model rather than to the environment.
            baseline_s = minutes(profile.baseline_minutes)
            phase("environment", "baseline", partial(time.sleep, baseline_s), baseline_s)
            for model in profile.chat_models:
                for other in [m.name for m in profile.chat_models if m.name != model.name]:
                    client.unload(other)

                def load(m: ChatModel = model) -> None:
                    first = client.chat(
                        m.name,
                        [{"role": "user", "content": "hi"}],
                        options={"num_ctx": profile.num_ctx, "num_predict": 1},
                        think=m.think,
                    )
                    rec(workload="load", model=m.name, load_s=first.load_s)

                phase(model.name, "load", load)
                phase(
                    model.name,
                    "planning",
                    partial(
                        workloads.run_planning,
                        client,
                        profile,
                        model,
                        minutes(profile.minutes.planning),
                        rec,
                    ),
                    minutes(profile.minutes.planning),
                )
                phase(
                    model.name,
                    "synthesis",
                    partial(
                        workloads.run_synthesis,
                        client,
                        profile,
                        model,
                        minutes(profile.minutes.synthesis),
                        rec,
                    ),
                    minutes(profile.minutes.synthesis),
                )
                phase(
                    model.name,
                    "mixed",
                    partial(
                        workloads.run_mixed,
                        client,
                        profile,
                        model,
                        embed_default,
                        minutes(profile.minutes.mixed),
                        rec,
                        connect,
                    ),
                    minutes(profile.minutes.mixed),
                )
            for model in profile.chat_models:
                client.unload(model.name)
            for embed in profile.embed_models:
                phase(
                    embed,
                    "embedding",
                    partial(
                        workloads.run_embedding,
                        client,
                        embed,
                        minutes(profile.minutes.embedding),
                        rec,
                    ),
                    minutes(profile.minutes.embedding),
                )
        finally:
            sampler.stop()
            client.close()
    (run_dir / "report.md").write_text(report.render(run_dir))
    print(f"\nDone. Report: {run_dir / 'report.md'}")
    return run_dir


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="byon-bench", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    sub = parser.add_subparsers(dest="cmd", required=True)
    for name in ("check", "run"):
        p = sub.add_parser(name)
        p.add_argument("--profile", type=Path, default=Path("benchmarks/profile.m0.yaml"))
        if name == "run":
            p.add_argument(
                "--quick",
                action="store_true",
                help="1 minute per workload: a smoke test, not a result",
            )
            p.add_argument("--out", type=Path, default=Path("var/bench"))
    p = sub.add_parser("golden", help="end-to-end golden set against the running stack (M6)")
    p.add_argument("--cases", type=Path, default=Path("deployments/autosphere/eval/golden.yaml"))
    p.add_argument("--base-url", default="https://localhost:8443")
    p.add_argument("--compose", default="docker compose -f infra/compose/compose.yaml")
    p.add_argument("--model", default="qwen3:4b", help="for the report; the stack's own model runs")
    p.add_argument("--only", nargs="*", help="case id prefixes, e.g. perm inj")
    p = sub.add_parser("routing", help="planner routing eval against the real model")
    p.add_argument("--cases", type=Path, default=Path("deployments/autosphere/eval/routing.yaml"))
    p.add_argument("--deployment", type=Path, default=Path("deployments/autosphere"))
    p.add_argument("--ollama-url", default="http://127.0.0.1:11434")
    p.add_argument("--model", default="qwen3:4b")
    p.add_argument("--num-ctx", type=int, default=4096)
    p.add_argument("--think", type=lambda v: v.lower() == "true", default=False)
    p = sub.add_parser("report")
    p.add_argument("--run", type=Path, required=True)
    p.add_argument("--output", type=Path, help="also write the report here")
    args = parser.parse_args(argv)

    if args.cmd == "golden":
        from byon_bench import golden

        return golden.main(args)
    if args.cmd == "routing":
        from byon_bench import routing

        return routing.main(args)
    if args.cmd == "report":
        text = report.render(args.run)
        (args.run / "report.md").write_text(text)
        if args.output:
            args.output.parent.mkdir(parents=True, exist_ok=True)
            args.output.write_text(text)
        print(text)
        return 0
    profile = Profile.load(args.profile)
    if args.cmd == "check":
        return cmd_check(profile)
    cmd_run(profile, args.quick, args.out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
