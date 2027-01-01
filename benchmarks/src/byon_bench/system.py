"""Machine information and the background memory/swap sampler.

On macOS the sampler reads the kernel memory-pressure level, swap usage, swap-in/out
counters and compressor size. On Linux (CI, the cloud sandbox) it falls back to
/proc so the harness can be tested; those numbers are not the Mac's.
"""

from __future__ import annotations

import json
import platform
import re
import shutil
import subprocess
import threading
import time
from pathlib import Path
from typing import Any, TextIO

from byon_bench.ollama import OllamaClient

PRESSURE_LEVELS = {1: "normal", 2: "warn", 4: "critical"}


def _run(*cmd: str, timeout: float = 10.0) -> str | None:
    if shutil.which(cmd[0]) is None:
        return None
    try:
        out = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, check=False)  # noqa: S603
    except (OSError, subprocess.TimeoutExpired):
        return None
    return out.stdout.strip() if out.returncode == 0 else None


# -- parsers (pure; unit-tested with captured macOS output) --------------------------


def parse_swapusage(text: str) -> dict[str, float]:
    """`sysctl -n vm.swapusage` -> MB values."""
    values = dict(re.findall(r"(total|used|free) = ([0-9.]+)M", text))
    return {f"swap_{k}_mb": float(v) for k, v in values.items()}


def parse_vm_stat(text: str) -> dict[str, int]:
    page = int(m[1]) if (m := re.search(r"page size of (\d+) bytes", text)) else 16384
    counters = {
        k.strip().lower(): int(v)
        for k, v in re.findall(r"^([A-Za-z\- ()]+):\s+(\d+)\.", text, re.M)
    }
    out = {
        "swapins": counters.get("swapins", 0),
        "swapouts": counters.get("swapouts", 0),
        "compressor_mb": counters.get("pages occupied by compressor", 0) * page // 2**20,
    }
    return out


def parse_memory_pressure(text: str) -> int | None:
    m = re.search(r"System-wide memory free percentage:\s*(\d+)%", text)
    return int(m[1]) if m else None


def parse_docker_stats(lines: str) -> dict[str, float]:
    units = {"B": 1 / 2**20, "KiB": 1 / 1024, "MiB": 1.0, "GiB": 1024.0}
    out: dict[str, float] = {}
    for line in lines.splitlines():
        if not line.strip():
            continue
        row = json.loads(line)
        used = row.get("MemUsage", "").split("/")[0].strip()
        if m := re.fullmatch(r"([0-9.]+)\s*([KMG]?i?B)", used):
            out[row.get("Name", "?")] = round(float(m[1]) * units.get(m[2], 1.0), 1)
    return out


def parse_ps(text: str, top: int = 8) -> dict[str, float]:
    """`ps -axo rss=,comm=` -> MB per program (helper processes summed under their app)."""
    totals: dict[str, float] = {}
    for line in text.splitlines():
        parts = line.strip().split(None, 1)
        if len(parts) != 2 or not parts[0].isdigit():
            continue
        name = parts[1].rsplit("/", 1)[-1]
        name = re.sub(
            r" Helper.*$", "", name
        )  # "Google Chrome Helper (Renderer)" -> "Google Chrome"
        totals[name] = totals.get(name, 0.0) + int(parts[0]) / 1024
    ranked = sorted(totals.items(), key=lambda kv: kv[1], reverse=True)[:top]
    return {k: round(v) for k, v in ranked}


# -- collection -----------------------------------------------------------------------


def collect_memory() -> dict[str, Any]:
    sample: dict[str, Any] = {}
    if platform.system() == "Darwin":
        if (level := _run("sysctl", "-n", "kern.memorystatus_vm_pressure_level")) is not None:
            sample["pressure_level"] = PRESSURE_LEVELS.get(int(level), level)
        if (free := _run("memory_pressure", "-Q")) is not None:
            sample["mem_free_pct"] = parse_memory_pressure(free)
        if (swap := _run("sysctl", "-n", "vm.swapusage")) is not None:
            sample.update(parse_swapusage(swap))
        if (vm := _run("vm_stat")) is not None:
            sample.update(parse_vm_stat(vm))
    elif Path("/proc/meminfo").exists():
        info = dict(re.findall(r"^(\w+):\s+(\d+) kB", Path("/proc/meminfo").read_text(), re.M))
        vmstat = dict(re.findall(r"^(\w+) (\d+)$", Path("/proc/vmstat").read_text(), re.M))
        total, swap_free = int(info.get("SwapTotal", 0)), int(info.get("SwapFree", 0))
        sample.update(
            mem_free_pct=round(100 * int(info["MemAvailable"]) / int(info["MemTotal"])),
            swap_total_mb=total / 1024,
            swap_used_mb=(total - swap_free) / 1024,
            swapins=int(vmstat.get("pswpin", 0)),
            swapouts=int(vmstat.get("pswpout", 0)),
        )
    return sample


def collect_containers() -> dict[str, float]:
    out = _run("docker", "stats", "--no-stream", "--format", "{{json .}}", timeout=20)
    return parse_docker_stats(out) if out else {}


class Sampler(threading.Thread):
    """Samples memory every `interval_s`, plus containers and Ollama every 3rd sample."""

    def __init__(self, out: TextIO, ollama: OllamaClient, interval_s: float = 5.0):
        super().__init__(daemon=True)
        self.out, self.ollama, self.interval_s = out, ollama, interval_s
        self.phase = "idle"
        self._halt = threading.Event()
        self._lock = threading.Lock()

    def stop(self) -> None:
        self._halt.set()
        self.join(timeout=30)

    def run(self) -> None:
        n = 0
        while not self._halt.is_set():
            sample: dict[str, Any] = {"ts": time.time(), "phase": self.phase, **collect_memory()}
            if n % 3 == 0:
                sample["containers_mb"] = collect_containers()
                # Program names and memory only, to attribute swap to what was running.
                if (ps := _run("ps", "-axo", "rss=,comm=")) is not None:
                    sample["top_processes_mb"] = parse_ps(ps)
                try:
                    sample["ollama_models"] = [
                        {
                            "name": m.get("name"),
                            "size_mb": m.get("size", 0) // 2**20,
                            "vram_mb": m.get("size_vram", 0) // 2**20,
                        }
                        for m in self.ollama.ps()
                    ]
                except Exception:
                    sample["ollama_models"] = None
            with self._lock:
                self.out.write(json.dumps(sample) + "\n")
                self.out.flush()
            n += 1
            self._halt.wait(self.interval_s)


def environment(ollama: OllamaClient, root: Path) -> dict[str, Any]:
    env: dict[str, Any] = {
        "platform": platform.platform(),
        "machine": platform.machine(),
        "python": platform.python_version(),
        "git_commit": _run("git", "-C", str(root), "rev-parse", "--short", "HEAD"),
        "docker_version": _run("docker", "version", "--format", "{{.Server.Version}}"),
        "docker_context": _run("docker", "context", "show"),
        "orbstack_version": _run("orbctl", "version"),
    }
    if platform.system() == "Darwin":
        env.update(
            hw_model=_run("sysctl", "-n", "hw.model"),
            cpu=_run("sysctl", "-n", "machdep.cpu.brand_string"),
            memory_gb=int(_run("sysctl", "-n", "hw.memsize") or 0) / 2**30,
            macos=_run("sw_vers", "-productVersion"),
            on_power=_run("pmset", "-g", "batt"),
        )
    try:
        env["ollama_version"] = ollama.version()
    except Exception:
        env["ollama_version"] = None
    return env
