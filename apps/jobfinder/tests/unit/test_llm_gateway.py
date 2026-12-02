"""The LLM gateway (spec #26: AC9, AC15, AC16, AC17, AC18)."""

import logging
from dataclasses import replace
from datetime import UTC, datetime
from typing import Any

import pytest
from pydantic import BaseModel
from pydantic_ai.models.openai import OpenAIResponsesModel

from jobfinder.llm import gateway as gateway_module
from jobfinder.llm.gateway import (
    EXTRACT_PREVIEW,
    REGISTRY,
    BudgetExceeded,
    LlmError,
    LlmGateway,
)
from jobfinder.storage.ledger import InMemoryCostLedger
from jobfinder.storage.secret_reader import OPENAI_API_KEY, InMemorySecretReader
from tests.unit.fake_model import ScriptedModel

NOW = datetime(2026, 12, 2, 12, 0)
MONTH = "2026-12"
CONFIG = REGISTRY[EXTRACT_PREVIEW]
PHONE = "+1 555 0123"
EMAIL = "alex@example.com"


class Answer(BaseModel):
    name: str | None = None


def make_gateway(
    scripted: ScriptedModel | None = None,
    *,
    ledger: InMemoryCostLedger | None = None,
    cap: float = 10.0,
    secrets: InMemorySecretReader | None = None,
    registry: dict[str, Any] | None = None,
) -> tuple[LlmGateway, InMemoryCostLedger]:
    ledger = ledger or InMemoryCostLedger()
    gateway = LlmGateway(
        ledger,
        secrets or InMemorySecretReader(),
        cap,
        clock=lambda: NOW,
        model_factory=(lambda _step: scripted.model) if scripted else None,
        registry=registry,
    )
    return gateway, ledger


async def call(gateway: LlmGateway, prompt: str = "text") -> Answer:
    return await gateway.run(EXTRACT_PREVIEW, Answer, "Extract the name.", prompt)


async def test_ac15_budget_guard_refuses_and_makes_no_call() -> None:
    scripted = ScriptedModel({"name": "Alex"})
    ledger = InMemoryCostLedger()
    ledger.add(MONTH, EXTRACT_PREVIEW, 0, 0, 10.0 - CONFIG.worst_case() + 0.001)
    gateway, _ = make_gateway(scripted, ledger=ledger)
    with pytest.raises(BudgetExceeded):
        await call(gateway)
    assert scripted.calls == []


async def test_ac15_guard_allows_a_call_that_fits_under_the_cap() -> None:
    scripted = ScriptedModel({"name": "Alex"})
    ledger = InMemoryCostLedger()
    ledger.add(MONTH, EXTRACT_PREVIEW, 0, 0, 10.0 - CONFIG.worst_case() - 0.001)
    gateway, _ = make_gateway(scripted, ledger=ledger)
    assert (await call(gateway)).name == "Alex"


async def test_ac16_each_call_writes_a_ledger_entry_with_tokens_and_cost() -> None:
    scripted = ScriptedModel({"name": "Alex"}, input_tokens=100, output_tokens=50)
    gateway, ledger = make_gateway(scripted)
    await call(gateway)
    await call(gateway)
    assert len(ledger.entries) == 2
    entry = ledger.entries[0]
    assert (entry["month"], entry["step"]) == (MONTH, EXTRACT_PREVIEW)
    assert (entry["input_tokens"], entry["output_tokens"]) == (100, 50)
    assert entry["cost"] == pytest.approx((100 * 0.10 + 50 * 0.50) / 1_000_000)


async def test_ac17_registry_settings_reach_the_agent(monkeypatch: pytest.MonkeyPatch) -> None:
    scripted = ScriptedModel({"name": "Alex"})
    seen: dict[str, Any] = {}
    real_agent = gateway_module.Agent

    def spy(*args: Any, **kwargs: Any) -> Any:
        seen.update(kwargs)
        seen["agent"] = real_agent(*args, **kwargs)
        return seen["agent"]

    monkeypatch.setattr(gateway_module, "Agent", spy)
    gateway, _ = make_gateway(scripted)
    await call(gateway)
    assert not seen["agent"].instrument  # no tracing
    assert "tools" not in seen and "toolsets" not in seen
    settings: dict[str, Any] = dict(scripted.calls[0].model_settings or {})
    assert settings["openai_store"] is False
    assert settings["openai_reasoning_effort"] == "low"
    assert scripted.calls[0].function_tools == []
    assert (CONFIG.model, CONFIG.request_limit, CONFIG.total_tokens_limit) == (
        "gpt-6-luna",
        3,
        30_000,
    )


def test_ac17_the_key_is_read_from_the_secret_reader_once() -> None:
    secrets = InMemorySecretReader({OPENAI_API_KEY: "sk-test-not-real"})
    gateway, _ = make_gateway(secrets=secrets)
    first = gateway.openai_model(CONFIG)
    second = gateway.openai_model(CONFIG)
    assert isinstance(first, OpenAIResponsesModel) and isinstance(second, OpenAIResponsesModel)
    assert secrets.reads == [OPENAI_API_KEY]


async def test_ac9_a_slow_model_times_out_after_one_call() -> None:
    scripted = ScriptedModel({"name": "Alex"}, delay=1.0)
    registry = {EXTRACT_PREVIEW: replace(CONFIG, timeout_seconds=0.05)}
    gateway, _ = make_gateway(scripted, registry=registry)
    with pytest.raises(LlmError) as info:
        await call(gateway)
    assert info.value.reason == "timeout"
    assert len(scripted.calls) == 1


async def test_ac9_a_failing_model_gives_model_error_without_its_message() -> None:
    scripted = ScriptedModel(fail=RuntimeError(f"boom {PHONE} {EMAIL}"))
    gateway, ledger = make_gateway(scripted)
    with pytest.raises(LlmError) as info:
        await call(gateway)
    assert info.value.reason == "model_error"
    assert PHONE not in str(info.value) and EMAIL not in str(info.value)
    assert info.value.__cause__ is None
    assert len(scripted.calls) == 1
    assert ledger.entries == []


async def test_invalid_output_is_reported_and_its_tokens_are_still_recorded() -> None:
    scripted = ScriptedModel({"name": ["not", "a", "string"]})
    gateway, ledger = make_gateway(scripted)
    with pytest.raises(LlmError) as info:
        await call(gateway)
    assert info.value.reason == "invalid_output"
    assert len(scripted.calls) <= CONFIG.request_limit
    assert ledger.entries  # the tokens were spent, so the cost is counted


async def test_ac18_logs_hold_no_prompt_text(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG)
    prompt = f"Alex Example {PHONE} {EMAIL}"
    ok, _ = make_gateway(ScriptedModel({"name": "Alex Example"}))
    await call(ok, prompt)
    failing, _ = make_gateway(ScriptedModel(fail=RuntimeError(prompt)))
    with pytest.raises(LlmError):
        await call(failing, prompt)
    for secret in (PHONE, EMAIL, "Alex Example"):
        assert secret not in caplog.text


async def test_the_default_clock_is_utc_so_the_ledger_month_is_a_utc_month() -> None:
    ledger = InMemoryCostLedger()
    gateway = LlmGateway(
        ledger, InMemorySecretReader(), 10.0, model_factory=lambda _s: ScriptedModel({}).model
    )
    assert gateway_module.utc_now().tzinfo is UTC
    await call(gateway)
    assert ledger.entries[0]["month"] == f"{datetime.now(UTC):%Y-%m}"
