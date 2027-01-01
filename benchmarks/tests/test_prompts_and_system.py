from __future__ import annotations

import random

from byon_bench.prompts import (
    TOOL_NAMES,
    context_chunks,
    plan_schema,
    routing_cases,
    synthesis_messages,
)
from byon_bench.system import (
    parse_docker_stats,
    parse_memory_pressure,
    parse_swapusage,
    parse_vm_stat,
)

VM_STAT = """Mach Virtual Memory Statistics: (page size of 16384 bytes)
Pages free:                               12345.
Pages occupied by compressor:             64000.
Swapins:                                    120.
Swapouts:                                   340.
"""


def test_routing_set_has_20_cases_with_known_tools() -> None:
    cases = routing_cases()
    assert len(cases) == 20
    for c in cases:
        assert set(c.required) <= set(TOOL_NAMES)
        assert set(c.allowed_extra) <= set(TOOL_NAMES)


def test_plan_schema_constrains_each_tool() -> None:
    schema = plan_schema()
    variants = schema["properties"]["steps"]["items"]["anyOf"]
    assert {v["properties"]["tool"]["enum"][0] for v in variants} == set(TOOL_NAMES)
    assert schema["properties"]["steps"]["maxItems"] == 3


def test_large_context_is_bigger_and_shuffled() -> None:
    rng = random.Random(0)  # noqa: S311
    small = synthesis_messages("small", rng)[1]["content"]
    large_a = synthesis_messages("large", rng)[1]["content"]
    large_b = synthesis_messages("large", rng)[1]["content"]
    assert len(large_a) > 3 * len(small)
    assert large_a != large_b
    assert len(context_chunks()) >= 40


def test_macos_parsers() -> None:
    assert parse_swapusage("total = 2048.00M  used = 1004.50M  free = 1043.50M  (encrypted)") == {
        "swap_total_mb": 2048.0,
        "swap_used_mb": 1004.5,
        "swap_free_mb": 1043.5,
    }
    assert parse_vm_stat(VM_STAT) == {"swapins": 120, "swapouts": 340, "compressor_mb": 1000}
    assert parse_memory_pressure("System-wide memory free percentage: 63%") == 63
    stats = (
        '{"Name":"byon-keycloak-1","MemUsage":"580.8MiB / 1GiB"}\n'
        '{"Name":"b","MemUsage":"1.5GiB / 2GiB"}'
    )
    assert parse_docker_stats(stats) == {"byon-keycloak-1": 580.8, "b": 1536.0}


def test_large_context_respects_token_budget() -> None:
    from byon_bench.prompts import estimated_tokens

    msgs = synthesis_messages("large", random.Random(1), large_tokens=2000)  # noqa: S311
    context = msgs[1]["content"]
    # Chunks stay within budget; document wrappers and the question add a little.
    assert 1500 < estimated_tokens(context) <= 2300


def test_targeted_profile_fits_its_context_window() -> None:
    from pathlib import Path

    from byon_bench.cli import context_warnings
    from byon_bench.profile import Profile

    root = Path(__file__).resolve().parents[1]
    assert context_warnings(Profile.load(root / "profile.m0-qwen3-4b-4k.yaml")) == []
    # A 4K window with the full corpus would silently truncate: the check must catch it.
    full = Profile.load(root / "profile.m0-qwen3-4b-4k.yaml").model_copy(
        update={"large_context_tokens": None}
    )
    assert context_warnings(full)


def test_ps_parser_groups_helpers() -> None:
    from byon_bench.system import parse_ps

    text = (
        " 512000 /Applications/Google Chrome.app/Contents/MacOS/Google Chrome\n"
        " 1024000 /Applications/Google Chrome.app/Contents/Frameworks/"
        "Google Chrome Helper (Renderer)\n"
        " 2048000 /usr/local/bin/ollama\n"
    )
    assert parse_ps(text) == {"ollama": 2000, "Google Chrome": 1500}
