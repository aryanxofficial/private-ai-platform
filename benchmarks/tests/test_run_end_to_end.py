"""Full `byon-bench run` against a fake Ollama: proves the harness, not the model."""

from __future__ import annotations

import json
from pathlib import Path

from byon_bench import cli
from byon_bench.profile import Profile


def test_quick_run_produces_report(tmp_path: Path, fake_ollama_url: str) -> None:
    pw = tmp_path / "pw"
    pw.write_text("x")
    if True:
        profile = Profile.model_validate(
            {
                "ollama_url": fake_ollama_url,
                "chat_models": [{"name": "fake:8b"}, {"name": "fake:4b", "think": False}],
                "embed_models": ["fake-embed"],
                "quick_minutes": 0.02,
                "warmup_minutes": 0,
                "sample_interval_s": 0.2,
                "baseline_minutes": 0.01,
                "minutes": {"planning": 1, "synthesis": 1, "mixed": 1, "embedding": 0},
                "database": {"port": 1, "password_file": str(pw)},  # unreachable on purpose
            }
        )
        run_dir = cli.cmd_run(profile, quick=True, out_root=tmp_path / "bench")

    rows = [json.loads(line) for line in (run_dir / "requests.jsonl").read_text().splitlines()]
    workloads = {r["workload"] for r in rows}
    assert {"load", "planning", "synthesis"} <= workloads
    assert "embedding" not in workloads  # 0 minutes = skipped
    phases = [
        json.loads(line)["workload"] for line in (run_dir / "phases.jsonl").read_text().splitlines()
    ]
    assert phases[0] == "baseline"
    planning = [r for r in rows if r["workload"] == "planning"]
    assert planning
    assert all(r["valid"] for r in planning)
    assert any(
        r["workload"] == "mixed" and "error" in r for r in rows
    )  # DB down: recorded, not fatal
    report = (run_dir / "report.md").read_text()
    assert "`fake:8b`" in report
    assert "Pass criteria" in report
    assert (run_dir / "samples.jsonl").read_text().strip()
