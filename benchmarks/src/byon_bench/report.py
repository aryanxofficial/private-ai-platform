"""Turns a run directory (env.json, profile.json, requests.jsonl, samples.jsonl) into
the markdown benchmark report, including pass/fail against the §8.5 criteria."""

from __future__ import annotations

import json
import statistics
from collections import defaultdict
from collections.abc import Callable, Iterable
from pathlib import Path
from typing import Any

from byon_bench.profile import Profile

SOAK_WINDOW_S = 300


def _load_jsonl(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


def _pct(values: Iterable[Any], q: float) -> float | None:
    """Nearest-rank percentile, ignoring missing values."""
    clean = sorted(float(v) for v in values if v is not None)
    if not clean:
        return None
    return clean[min(len(clean) - 1, max(0, round(q * (len(clean) - 1))))]


def _fmt(v: float | None, digits: int = 1, suffix: str = "") -> str:
    return "n/a" if v is None else f"{v:.{digits}f}{suffix}"


def _rate(rows: list[dict[str, Any]], key: str) -> float | None:
    scored = [r for r in rows if key in r]
    return sum(bool(r[key]) for r in scored) / len(scored) if scored else None


def summarise(run_dir: Path) -> dict[str, Any]:
    profile = Profile.model_validate(json.loads((run_dir / "profile.json").read_text()))
    requests = _load_jsonl(run_dir / "requests.jsonl")
    samples = _load_jsonl(run_dir / "samples.jsonl")
    phases = _load_jsonl(run_dir / "phases.jsonl")

    by: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
    for r in requests:
        by[(r["workload"], r["model"])].append(r)

    models: dict[str, dict[str, Any]] = {}
    for m in profile.chat_models:
        plan = by.get(("planning", m.name), [])
        synth = by.get(("synthesis", m.name), [])
        mixed = [r for r in by.get(("mixed", m.name), []) if "e2e_s" in r]
        large = [r for r in synth if r.get("size") == "large" and "error" not in r]
        small = [r for r in synth if r.get("size") == "small" and "error" not in r]
        soak_tail = []
        if synth:
            end = max(r["ts"] for r in synth)
            soak_tail = [
                r["gen_tok_s"]
                for r in synth
                if r.get("gen_tok_s") and r["ts"] >= end - SOAK_WINDOW_S
            ]
            start = min(r["ts"] for r in synth)
            soak_head = [
                r["gen_tok_s"]
                for r in synth
                if r.get("gen_tok_s") and r["ts"] <= start + SOAK_WINDOW_S
            ]
        else:
            soak_head = []
        models[m.name] = {
            "plan_requests": len(plan),
            "plan_errors": sum(bool(r.get("error")) for r in plan),
            "valid_rate": _rate(plan, "valid"),
            "outcome_rate": _rate(plan, "outcome_ok"),
            "tool_rate": _rate(plan, "tools_ok"),
            "args_rate": _rate(plan, "args_ok"),
            "plan_p50_s": _pct([r.get("total_s") for r in plan], 0.5),
            "plan_p95_s": _pct([r.get("total_s") for r in plan], 0.95),
            "plan_prompt_tokens": _pct([r.get("prompt_tokens") for r in plan], 0.5),
            "small_prompt_tokens": _pct([r["prompt_tokens"] for r in small], 0.5),
            "large_prompt_tokens": _pct([r["prompt_tokens"] for r in large], 0.5),
            "small_ttft_p50_s": _pct([r["ttft_s"] for r in small], 0.5),
            "large_ttft_p50_s": _pct([r["ttft_s"] for r in large], 0.5),
            "large_ttft_p95_s": _pct([r["ttft_s"] for r in large], 0.95),
            "prefill_tok_s_p50": _pct([r["prefill_tok_s"] for r in large], 0.5),
            "gen_tok_s_p50": _pct([r["gen_tok_s"] for r in synth if r.get("gen_tok_s")], 0.5),
            "gen_tok_s_first5": statistics.median(soak_head) if soak_head else None,
            "gen_tok_s_last5": statistics.median(soak_tail) if soak_tail else None,
            "synth_errors": sum(bool(r.get("error")) for r in synth),
            "mixed_e2e_p50_s": _pct([r["e2e_s"] for r in mixed], 0.5),
            "mixed_e2e_p95_s": _pct([r["e2e_s"] for r in mixed], 0.95),
            "mixed_errors": sum(bool(r.get("error")) for r in by.get(("mixed", m.name), [])),
            "memory": _memory(samples, phases, m.name, profile.warmup_minutes * 60),
        }
    baseline = _baseline(samples, phases)
    errors: dict[str, int] = defaultdict(int)
    for r in requests:
        if r.get("error"):
            errors[f"{r['workload']} / {r['model']} / {r['error']}"] += 1
    processes: dict[str, float] = {}
    for sample in samples:
        for name, mb in (sample.get("top_processes_mb") or {}).items():
            processes[name] = max(processes.get(name, 0.0), mb)
    embeds = {
        e: {
            "vectors_per_s_p50": _pct(
                [r.get("vectors_per_s") for r in by.get(("embedding", e), [])], 0.5
            ),
            "errors": sum(bool(r.get("error")) for r in by.get(("embedding", e), [])),
        }
        for e in profile.embed_models
    }
    return {
        "profile": profile,
        "models": models,
        "embeds": embeds,
        "baseline": baseline,
        "errors": dict(errors),
        "processes": dict(sorted(processes.items(), key=lambda kv: kv[1], reverse=True)[:10]),
    }


def _baseline(samples: list[dict[str, Any]], phases: list[dict[str, Any]]) -> dict[str, Any]:
    span = next((p for p in phases if p.get("workload") == "baseline"), None)
    if not span:
        return {}
    window = [s for s in samples if span["start"] <= s["ts"] <= span["end"]]
    swap = [s["swap_used_mb"] for s in window if s.get("swap_used_mb") is not None]
    free = [s["mem_free_pct"] for s in window if s.get("mem_free_pct") is not None]
    return {
        "swap_used_mb_end": swap[-1] if swap else None,
        "swap_growth_mb": (max(swap) - swap[0]) if swap else None,
        "min_free_pct": min(free, default=None),
    }


def _memory(
    samples: list[dict[str, Any]], phases: list[dict[str, Any]], model: str, warmup_s: float
) -> dict[str, Any]:
    spans = [(p["start"], p["end"]) for p in phases if p.get("model") == model and p.get("end")]
    if not spans:
        return {}
    start, end = min(s for s, _ in spans), max(e for _, e in spans)
    window = [s for s in samples if start <= s["ts"] <= end]
    after = [s for s in window if s["ts"] >= start + warmup_s]
    swap: list[float] = [
        float(s["swap_used_mb"]) for s in after if s.get("swap_used_mb") is not None
    ]
    levels = [s.get("pressure_level") for s in window if s.get("pressure_level")]
    swapouts = [s["swapouts"] for s in after if "swapouts" in s]
    containers = [
        sum((s.get("containers_mb") or {}).values()) for s in window if s.get("containers_mb")
    ]
    ollama = [
        sum(m["size_mb"] for m in s["ollama_models"]) for s in window if s.get("ollama_models")
    ]
    return {
        "swap_growth_mb": (max(swap) - swap[0]) if swap else None,
        "swapouts_after_warmup": (swapouts[-1] - swapouts[0]) if len(swapouts) > 1 else None,
        "worst_pressure": (
            "critical"
            if "critical" in levels
            else "warn"
            if "warn" in levels
            else "normal"
            if levels
            else None
        ),
        "min_free_pct": min(
            (s["mem_free_pct"] for s in window if s.get("mem_free_pct") is not None), default=None
        ),
        "containers_mb_max": max(containers, default=None),
        "ollama_mb_max": max(ollama, default=None),
        "compressor_mb_max": max((s.get("compressor_mb", 0) for s in window), default=None),
    }


def verdict(m: dict[str, Any], c: Any) -> list[tuple[str, bool | None, str]]:
    mem = m["memory"]

    def check(value: float | None, ok: bool) -> bool | None:
        return None if value is None else ok

    return [
        (
            "Valid plans",
            check(m["valid_rate"], (m["valid_rate"] or 0) >= c.min_valid_plan_rate),
            f"{_fmt((m['valid_rate'] or 0) * 100)}% (≥ {c.min_valid_plan_rate:.0%})",
        ),
        (
            "Correct tool",
            check(m["tool_rate"], (m["tool_rate"] or 0) >= c.min_correct_tool_rate),
            f"{_fmt((m['tool_rate'] or 0) * 100)}% (≥ {c.min_correct_tool_rate:.0%})",
        ),
        (
            "TTFT p50, large prompt",
            check(
                m["large_ttft_p50_s"], (m["large_ttft_p50_s"] or 1e9) <= c.max_synthesis_ttft_p50_s
            ),
            f"{_fmt(m['large_ttft_p50_s'])} s (≤ {c.max_synthesis_ttft_p50_s} s)",
        ),
        (
            "Generation after soak",
            check(m["gen_tok_s_last5"], (m["gen_tok_s_last5"] or 0) >= c.min_gen_tok_s_after_soak),
            f"{_fmt(m['gen_tok_s_last5'])} tok/s (≥ {c.min_gen_tok_s_after_soak})",
        ),
        (
            "Swap growth after warm-up",
            check(
                mem.get("swap_growth_mb"), (mem.get("swap_growth_mb") or 0) <= c.max_swap_growth_mb
            ),
            f"{_fmt(mem.get('swap_growth_mb'), 0)} MB (≤ {c.max_swap_growth_mb:.0f} MB)",
        ),
        (
            "Memory pressure never critical",
            check(mem.get("worst_pressure"), mem.get("worst_pressure") != c.pressure_never),
            f"worst: {mem.get('worst_pressure') or 'n/a'}",
        ),
    ]


def render(run_dir: Path) -> str:
    s = summarise(run_dir)
    profile: Profile = s["profile"]
    env = json.loads((run_dir / "env.json").read_text())
    mark = {True: "✅ pass", False: "❌ fail", None: "n/a (no data)"}
    meta_file = run_dir / "run.json"
    quick = json.loads(meta_file.read_text()).get("quick", False) if meta_file.exists() else False
    out = [
        "# M0 benchmark report",
        "",
        f"Run: `{run_dir.name}`. Generated by `byon-bench report`. Protocol: architecture §8.5.",
        "",
        *(
            [
                f"> **Quick run ({profile.quick_minutes} min per workload): "
                "a smoke test of the harness, "
                "not a result.** Use a full run for the O3 decision.",
                "",
            ]
            if quick
            else []
        ),
        "## Environment",
        "",
        "| Item | Value |",
        "|------|-------|",
    ]
    for key in (
        "hw_model",
        "cpu",
        "memory_gb",
        "macos",
        "platform",
        "ollama_version",
        "docker_context",
        "docker_version",
        "orbstack_version",
        "git_commit",
    ):
        if env.get(key) is not None:
            out.append(f"| {key} | {env[key]} |")
    out += ["", "**Load profile:**", ""]
    out += [f"- {k}: {v}" for k, v in profile.load_profile.items()] or ["- (not recorded)"]
    out += [
        f"- Context window: {profile.num_ctx} tokens, temperature {profile.temperature}",
        (
            f"- Minutes per workload: {profile.quick_minutes} (quick run)"
            if quick
            else f"- Minutes per workload: planning {profile.minutes.planning}, synthesis "
            f"{profile.minutes.synthesis}, mixed {profile.minutes.mixed}, "
            f"embedding {profile.minutes.embedding}"
        ),
        "",
        "## Results per chat model",
        "",
        "| Metric | " + " | ".join(f"`{n}`" for n in s["models"]) + " |",
        "|---|" + "---|" * len(s["models"]),
    ]
    rows: list[tuple[str, Callable[[dict[str, Any]], str]]] = [
        ("Planning requests (errors)", lambda m: f"{m['plan_requests']} ({m['plan_errors']})"),
        (
            "Valid plan rate",
            lambda m: (
                _fmt((m["valid_rate"] or 0) * 100, 1, "%") if m["valid_rate"] is not None else "n/a"
            ),
        ),
        (
            "Correct outcome",
            lambda m: (
                _fmt((m["outcome_rate"] or 0) * 100, 1, "%")
                if m["outcome_rate"] is not None
                else "n/a"
            ),
        ),
        (
            "Correct tools",
            lambda m: (
                _fmt((m["tool_rate"] or 0) * 100, 1, "%") if m["tool_rate"] is not None else "n/a"
            ),
        ),
        (
            "Correct arguments",
            lambda m: (
                _fmt((m["args_rate"] or 0) * 100, 1, "%") if m["args_rate"] is not None else "n/a"
            ),
        ),
        (
            "Plan latency p50 / p95 (s)",
            lambda m: f"{_fmt(m['plan_p50_s'])} / {_fmt(m['plan_p95_s'])}",
        ),
        (
            "Prompt tokens: plan / small / large",
            lambda m: (
                f"{_fmt(m['plan_prompt_tokens'], 0)} / "
                f"{_fmt(m['small_prompt_tokens'], 0)} / {_fmt(m['large_prompt_tokens'], 0)}"
            ),
        ),
        ("TTFT p50, small prompt (s)", lambda m: _fmt(m["small_ttft_p50_s"])),
        (
            "TTFT p50 / p95, large prompt (s)",
            lambda m: f"{_fmt(m['large_ttft_p50_s'])} / {_fmt(m['large_ttft_p95_s'])}",
        ),
        ("Prefill tok/s p50 (large)", lambda m: _fmt(m["prefill_tok_s_p50"], 0)),
        ("Generation tok/s p50", lambda m: _fmt(m["gen_tok_s_p50"])),
        (
            "Generation tok/s: first 5 min → last 5 min",
            lambda m: f"{_fmt(m['gen_tok_s_first5'])} → {_fmt(m['gen_tok_s_last5'])}",
        ),
        (
            "Mixed end-to-end p50 / p95 (s)",
            lambda m: f"{_fmt(m['mixed_e2e_p50_s'])} / {_fmt(m['mixed_e2e_p95_s'])}",
        ),
        ("Errors: synthesis / mixed", lambda m: f"{m['synth_errors']} / {m['mixed_errors']}"),
        ("Ollama resident max (MB)", lambda m: _fmt(m["memory"].get("ollama_mb_max"), 0)),
        ("Containers max (MB)", lambda m: _fmt(m["memory"].get("containers_mb_max"), 0)),
        ("Swap growth after warm-up (MB)", lambda m: _fmt(m["memory"].get("swap_growth_mb"), 0)),
        (
            "Swap-outs after warm-up (pages)",
            lambda m: _fmt(m["memory"].get("swapouts_after_warmup"), 0),
        ),
        ("Worst memory pressure", lambda m: m["memory"].get("worst_pressure") or "n/a"),
        ("Min free memory (%)", lambda m: _fmt(m["memory"].get("min_free_pct"), 0)),
    ]
    for label, fn in rows:
        out.append(f"| {label} | " + " | ".join(fn(m) for m in s["models"].values()) + " |")

    if s["baseline"]:
        b = s["baseline"]
        out += [
            "",
            "## Baseline (stack + desktop load, no model loaded)",
            "",
            f"- Swap used at end of baseline: {_fmt(b['swap_used_mb_end'], 0)} MB "
            f"(growth during baseline: {_fmt(b['swap_growth_mb'], 0)} MB)",
            f"- Minimum free memory: {_fmt(b['min_free_pct'], 0)}%",
        ]
    if s["processes"]:
        out += [
            "",
            "## Largest programs by memory (max during run)",
            "",
            "| Program | MB |",
            "|---|---|",
        ]
        out += [f"| {name} | {mb:.0f} |" for name, mb in s["processes"].items()]
    if s["errors"]:
        out += ["", "## Errors by kind", "", "| Workload / model / error | Count |", "|---|---|"]
        out += [f"| {k} | {v} |" for k, v in sorted(s["errors"].items())]
    out += ["", "## Embedding models", "", "| Model | Vectors/s p50 | Errors |", "|---|---|---|"]
    out += [
        f"| `{e}` | {_fmt(v['vectors_per_s_p50'])} | {v['errors']} |"
        for e, v in s["embeds"].items()
    ]

    out += ["", "## Pass criteria (§8.5)", ""]
    passing = []
    for name, m in s["models"].items():
        checks = verdict(m, profile.criteria)
        out += [f"### `{name}`", "", "| Criterion | Result | Measured |", "|---|---|---|"]
        out += [f"| {label} | {mark[ok]} | {detail} |" for label, ok, detail in checks]
        out.append("")
        if all(ok for _, ok, _ in checks):
            passing.append((m["args_rate"] or 0, m["gen_tok_s_last5"] or 0, name))
    out += ["## Decision (O3)", ""]
    if passing:
        best = max(passing)[2]
        out.append(
            f"Suggested default chat model: **`{best}`**: it passes every criterion with the best "
            "argument accuracy, then generation speed as the tie-break. Confirm before adopting."
        )
    else:
        out.append(
            "No chat model passed every criterion. Apply the §8.5 fallback order: "
            "`num_ctx` 6K, then a 4B-class model, then reopen the architecture."
        )
    out += [
        "",
        "_Numbers are from one run on one machine; re-run with the same profile to compare._",
        "",
    ]
    return "\n".join(out)
