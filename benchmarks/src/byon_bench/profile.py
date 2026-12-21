"""Benchmark profile: models, durations, load profile and pass criteria (YAML)."""

from __future__ import annotations

from pathlib import Path

import yaml
from pydantic import BaseModel, Field


class ChatModel(BaseModel):
    name: str
    think: bool | None = None  # send `think: false` to thinking models (e.g. Qwen3)


class Durations(BaseModel):
    """Minutes per workload; 0 skips it."""

    planning: float = 15
    synthesis: float = 15
    mixed: float = 15
    embedding: float = 15


class Database(BaseModel):
    host: str = "127.0.0.1"
    port: int = 55432
    dbname: str = "autosphere_biz"
    user: str = "byon_biz_ro"
    password_file: Path = Path("var/secrets/byon_biz_ro_db_password")


class Criteria(BaseModel):
    """Proposed pass criteria from architecture §8.5."""

    min_valid_plan_rate: float = 0.90
    min_correct_tool_rate: float = 0.85
    max_synthesis_ttft_p50_s: float = 6.0  # large (~3-4K token) prompt
    min_gen_tok_s_after_soak: float = 12.0  # last 5 minutes of the synthesis run
    max_swap_growth_mb: float = 256.0  # after warm-up
    pressure_never: str = "critical"


class Profile(BaseModel):
    ollama_url: str = "http://127.0.0.1:11434"
    chat_models: list[ChatModel]
    embed_models: list[str]
    num_ctx: int = 8192
    temperature: float = 0.0
    minutes: Durations = Field(default_factory=Durations)
    quick_minutes: float = 1.0
    warmup_minutes: float = 2.0
    # Minutes of sampling with no model loaded, before the first model (0 = skip).
    baseline_minutes: float = 0.0
    # Token budget for the "large" synthesis context; None = the whole fixture corpus
    # (~4K tokens). Must fit num_ctx together with the system prompt and the answer.
    large_context_tokens: int | None = None
    sample_interval_s: float = 5.0
    database: Database = Field(default_factory=Database)
    load_profile: dict[str, str] = Field(default_factory=dict)
    criteria: Criteria = Field(default_factory=Criteria)

    @classmethod
    def load(cls, path: Path) -> Profile:
        return cls.model_validate(yaml.safe_load(path.read_text()))
