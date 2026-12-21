"""The four §8.5 workloads. Each runs until its deadline and records one JSON line per
request. Failures are recorded and the run continues: a 15-minute soak should not end
on one timeout."""

from __future__ import annotations

import itertools
import json
import random
import threading
import time
from collections.abc import Callable
from dataclasses import asdict
from typing import Any, TextIO

import psycopg

from byon_bench.ollama import ChatResult, OllamaClient
from byon_bench.profile import ChatModel, Profile
from byon_bench.prompts import (
    context_chunks,
    plan_schema,
    planner_system_prompt,
    routing_cases,
    synthesis_messages,
)
from byon_bench.scoring import score_plan

STOCK_SQL = (
    "SELECT model_name, variant_name, fuel_type, ex_showroom_price_inr, dealership_name, city, "
    "units_available FROM inventory.v_available_stock WHERE body_type = %s AND "
    "ex_showroom_price_inr <= %s ORDER BY ex_showroom_price_inr LIMIT 50"
)


class Recorder:
    def __init__(self, out: TextIO):
        self.out = out
        self._lock = threading.Lock()

    def __call__(self, **row: Any) -> None:
        row.setdefault("ts", time.time())
        with self._lock:
            self.out.write(json.dumps(row, default=str) + "\n")
            self.out.flush()


def _chat_fields(r: ChatResult) -> dict[str, Any]:
    d = asdict(r)
    d.pop("content")
    d["prefill_tok_s"] = r.prefill_tok_s
    d["gen_tok_s"] = r.gen_tok_s
    return d


def _options(profile: Profile, num_predict: int) -> dict[str, Any]:
    return {
        "num_ctx": profile.num_ctx,
        "temperature": profile.temperature,
        "num_predict": num_predict,
    }


def _plan(client: OllamaClient, profile: Profile, model: ChatModel, question: str) -> ChatResult:
    return client.chat(
        model.name,
        [
            {"role": "system", "content": planner_system_prompt()},
            {"role": "user", "content": question},
        ],
        options=_options(profile, 256),
        fmt=plan_schema(),
        think=model.think,
    )


def run_planning(
    client: OllamaClient, profile: Profile, model: ChatModel, seconds: float, rec: Recorder
) -> None:
    deadline = time.monotonic() + seconds
    for rep in itertools.count():
        for i, case in enumerate(routing_cases()):
            if time.monotonic() >= deadline:
                return
            try:
                result = _plan(client, profile, model, case.question)
                score = score_plan(result.content, case)
                rec(
                    workload="planning",
                    model=model.name,
                    rep=rep,
                    case=i,
                    **_chat_fields(result),
                    **asdict(score),
                )
            except Exception as exc:
                rec(
                    workload="planning", model=model.name, rep=rep, case=i, error=type(exc).__name__
                )


def run_synthesis(
    client: OllamaClient,
    profile: Profile,
    model: ChatModel,
    seconds: float,
    rec: Recorder,
    seed: int = 1,
) -> None:
    rng = random.Random(seed)  # noqa: S311 - prompt shuffling, not security
    deadline = time.monotonic() + seconds
    for n in itertools.count():
        if time.monotonic() >= deadline:
            return
        size = "small" if n % 2 == 0 else "large"
        try:
            result = client.chat(
                model.name,
                synthesis_messages(size, rng, profile.large_context_tokens),
                options=_options(profile, 300),
                think=model.think,
            )
            rec(workload="synthesis", model=model.name, size=size, **_chat_fields(result))
        except Exception as exc:
            rec(workload="synthesis", model=model.name, size=size, error=type(exc).__name__)


def run_embedding(
    client: OllamaClient, model: str, seconds: float, rec: Recorder, batch: int = 32
) -> None:
    chunks = list(context_chunks())
    corpus = [f"search_document: {chunks[i % len(chunks)]} (copy {i})" for i in range(500)]
    deadline = time.monotonic() + seconds
    for rep in itertools.count():
        for start in range(0, len(corpus), batch):
            if time.monotonic() >= deadline:
                return
            try:
                count, wall = client.embed(model, corpus[start : start + batch])
                rec(
                    workload="embedding",
                    model=model,
                    rep=rep,
                    vectors=count,
                    wall_s=wall,
                    vectors_per_s=count / wall if wall else None,
                )
            except Exception as exc:
                rec(workload="embedding", model=model, rep=rep, error=type(exc).__name__)


class DbLoad(threading.Thread):
    """Light concurrent load on Postgres while the mixed workload runs."""

    def __init__(self, connect: Callable[[], psycopg.Connection[Any]], interval_s: float = 0.5):
        super().__init__(daemon=True)
        self.connect, self.interval_s = connect, interval_s
        self._halt = threading.Event()
        self.queries = 0
        self.errors = 0

    def stop(self) -> None:
        self._halt.set()
        self.join(timeout=10)

    def run(self) -> None:
        try:
            with self.connect() as conn:
                while not self._halt.is_set():
                    try:
                        conn.execute(STOCK_SQL, ("SUV", 2_000_000)).fetchall()
                        self.queries += 1
                    except psycopg.Error:
                        self.errors += 1
                    self._halt.wait(self.interval_s)
        except psycopg.Error:
            self.errors += 1


def run_mixed(
    client: OllamaClient,
    profile: Profile,
    model: ChatModel,
    embed_model: str,
    seconds: float,
    rec: Recorder,
    connect: Callable[[], psycopg.Connection[Any]],
) -> None:
    """One full question shape: embed -> plan -> SQL -> synthesise, back to back."""
    rng = random.Random(2)  # noqa: S311
    cases = [c for c in routing_cases() if c.outcome == "tools"]
    load = DbLoad(connect)
    load.start()
    deadline = time.monotonic() + seconds
    try:
        with connect() as conn:
            for n in itertools.count():
                if time.monotonic() >= deadline:
                    break
                case = cases[n % len(cases)]
                started = time.perf_counter()
                row: dict[str, Any] = {
                    "workload": "mixed",
                    "model": model.name,
                    "case": case.question,
                }
                try:
                    _, row["embed_s"] = client.embed(
                        embed_model, [f"search_query: {case.question}"]
                    )
                    plan = _plan(client, profile, model, case.question)
                    row["plan_s"] = plan.total_s
                    t = time.perf_counter()
                    rows = conn.execute(STOCK_SQL, ("SUV", 1_500_000)).fetchall()
                    row["db_s"], row["db_rows"] = time.perf_counter() - t, len(rows)
                    messages = synthesis_messages("small", rng)
                    messages[1]["content"] += "\n\nData rows:\n" + "\n".join(map(str, rows[:20]))
                    synth = client.chat(
                        model.name, messages, options=_options(profile, 300), think=model.think
                    )
                    row.update(
                        synth_ttft_s=synth.ttft_s, synth_s=synth.total_s, gen_tok_s=synth.gen_tok_s
                    )
                    row["e2e_s"] = time.perf_counter() - started
                except Exception as exc:
                    row["error"] = type(exc).__name__
                rec(**row)
    finally:
        load.stop()
        rec(workload="mixed_db_load", model=model.name, queries=load.queries, errors=load.errors)
