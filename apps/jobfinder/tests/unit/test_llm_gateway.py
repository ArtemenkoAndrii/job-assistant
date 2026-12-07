"""The LLM gateway (spec #26: AC9, AC15, AC16, AC17, AC18; spec #28: AC10)."""

import asyncio
import json
import logging
from dataclasses import replace
from datetime import UTC, datetime
from typing import Annotated, Any

import pytest
from pydantic import BaseModel, StringConstraints
from pydantic_ai import WebSearchTool
from pydantic_ai.messages import (
    ModelMessage,
    ModelResponse,
    NativeToolCallPart,
    NativeToolReturnPart,
    TextPart,
)
from pydantic_ai.models.function import AgentInfo, FunctionModel
from pydantic_ai.models.openai import OpenAIResponsesModel
from pydantic_ai.usage import RequestUsage

from jobfinder.llm import gateway as gateway_module
from jobfinder.llm.gateway import (
    EMPLOYER_SEARCH,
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


def web_search_model(
    answer: dict[str, Any], search_count: int, *, delay: float = 0.0
) -> FunctionModel:
    """A `FunctionModel` whose response carries `search_count` real `web_search` call/return pairs,
    then the structured answer."""

    async def respond(_messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        if delay:
            await asyncio.sleep(delay)
        parts: list[Any] = []
        for i in range(search_count):
            parts.append(
                NativeToolCallPart(tool_name=WebSearchTool.kind, tool_call_id=f"c{i}", args={})
            )
            parts.append(
                NativeToolReturnPart(
                    tool_name=WebSearchTool.kind,
                    tool_call_id=f"c{i}",
                    content={
                        "status": "completed",
                        "sources": [{"type": "url", "url": f"https://example.com/{i}"}],
                    },
                )
            )
        # `run_with_tools` asks for NativeOutput: the answer is JSON text, not an output tool.
        parts.append(TextPart(json.dumps(answer)))
        return ModelResponse(parts=parts, usage=RequestUsage(input_tokens=10, output_tokens=5))

    return FunctionModel(respond)


@pytest.mark.parametrize("search_count", [0, 1, 2])
async def test_ac10_the_hosted_tool_fee_is_charged_once_per_actual_web_search_part(
    search_count: int,
) -> None:
    model = web_search_model({"name": "Alex"}, search_count)
    ledger = InMemoryCostLedger()
    gateway = LlmGateway(
        ledger, InMemorySecretReader(), 10.0, clock=lambda: NOW, model_factory=lambda _s: model
    )
    result = await gateway.run_with_tools(
        EMPLOYER_SEARCH, Answer, "inst", "prompt", [WebSearchTool()]
    )
    config = REGISTRY[EMPLOYER_SEARCH]
    assert result.search_calls == search_count
    assert result.search_urls == {f"https://example.com/{i}" for i in range(search_count)}
    expected_cost = config.cost(10, 5, search_count)
    assert ledger.entries[0]["cost"] == pytest.approx(expected_cost)
    assert expected_cost == pytest.approx((10 * 0.10 + 5 * 0.50) / 1_000_000 + search_count * 0.01)


async def test_ac10_run_gets_no_tools_and_counts_no_web_search_calls() -> None:
    model = web_search_model({"name": "Alex"}, 2)  # parts present, but `run` offers no tool
    gateway = LlmGateway(
        InMemoryCostLedger(), InMemorySecretReader(), 10.0, model_factory=lambda _s: model
    )
    answer = await gateway.run(EMPLOYER_SEARCH, Answer, "inst", "prompt")
    assert answer.name == "Alex"


async def test_run_with_tools_budget_guard_refuses_and_makes_no_call() -> None:
    config = REGISTRY[EMPLOYER_SEARCH]
    model = web_search_model({"name": "Alex"}, 1)
    ledger = InMemoryCostLedger()
    ledger.add("2026-12", EMPLOYER_SEARCH, 0, 0, 10.0 - config.worst_case() + 0.001)
    gateway = LlmGateway(
        ledger, InMemorySecretReader(), 10.0, clock=lambda: NOW, model_factory=lambda _s: model
    )
    with pytest.raises(BudgetExceeded):
        await gateway.run_with_tools(EMPLOYER_SEARCH, Answer, "inst", "prompt", [WebSearchTool()])


async def test_run_with_tools_times_out_like_run() -> None:
    model = web_search_model({"name": "Alex"}, 1, delay=1.0)
    registry = {EMPLOYER_SEARCH: replace(REGISTRY[EMPLOYER_SEARCH], timeout_seconds=0.05)}
    gateway = LlmGateway(
        InMemoryCostLedger(),
        InMemorySecretReader(),
        10.0,
        model_factory=lambda _s: model,
        registry=registry,
    )
    with pytest.raises(LlmError) as info:
        await gateway.run_with_tools(EMPLOYER_SEARCH, Answer, "inst", "prompt", [WebSearchTool()])
    assert info.value.reason == "timeout"


async def test_run_with_tools_charges_one_tool_fee_when_the_call_times_out() -> None:
    """#28 R7: the provider's own search may already have run before the overall call timed
    out; `max_tool_calls` caps it at one, so one fee is charged even without a `result`."""
    model = web_search_model({"name": "Alex"}, 1, delay=1.0)
    registry = {EMPLOYER_SEARCH: replace(REGISTRY[EMPLOYER_SEARCH], timeout_seconds=0.05)}
    ledger = InMemoryCostLedger()
    gateway = LlmGateway(
        ledger,
        InMemorySecretReader(),
        10.0,
        clock=lambda: NOW,
        model_factory=lambda _s: model,
        registry=registry,
    )
    with pytest.raises(LlmError):
        await gateway.run_with_tools(EMPLOYER_SEARCH, Answer, "inst", "prompt", [WebSearchTool()])
    assert ledger.entries[0]["cost"] == pytest.approx(REGISTRY[EMPLOYER_SEARCH].tool_fee_usd)


async def test_run_with_tools_charges_one_tool_fee_when_the_model_call_fails() -> None:
    scripted = ScriptedModel(fail=RuntimeError("boom"))
    ledger = InMemoryCostLedger()
    gateway = LlmGateway(
        ledger,
        InMemorySecretReader(),
        10.0,
        clock=lambda: NOW,
        model_factory=lambda _s: scripted.model,
    )
    with pytest.raises(LlmError):
        await gateway.run_with_tools(EMPLOYER_SEARCH, Answer, "inst", "prompt", [WebSearchTool()])
    assert ledger.entries[0]["cost"] == pytest.approx(REGISTRY[EMPLOYER_SEARCH].tool_fee_usd)


async def test_run_does_not_charge_a_tool_fee_when_a_toolless_call_fails() -> None:
    """`run()` never passes native tools, so a failure there never charges a phantom fee."""
    scripted = ScriptedModel(fail=RuntimeError("boom"))
    gateway, ledger = make_gateway(scripted)
    with pytest.raises(LlmError):
        await call(gateway)
    assert ledger.entries == []


def test_worst_case_adds_the_tool_fee_for_a_step_that_has_one() -> None:
    config = REGISTRY[EMPLOYER_SEARCH]
    tokens_only = config.total_tokens_limit * config.output_price / 1_000_000
    assert config.worst_case() == pytest.approx(tokens_only + config.tool_fee_usd)
    assert CONFIG.worst_case() == pytest.approx(
        CONFIG.total_tokens_limit * CONFIG.output_price / 1_000_000
    )  # EXTRACT_PREVIEW has no tool fee: unchanged


async def test_run_with_tools_passes_the_native_tool_as_a_capability(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    model = web_search_model({"name": "Alex"}, 1)
    seen: dict[str, Any] = {}
    real_agent = gateway_module.Agent

    def spy(*args: Any, **kwargs: Any) -> Any:
        seen.update(kwargs)
        return real_agent(*args, **kwargs)

    monkeypatch.setattr(gateway_module, "Agent", spy)
    gateway = LlmGateway(
        InMemoryCostLedger(), InMemorySecretReader(), 10.0, model_factory=lambda _s: model
    )
    await gateway.run_with_tools(EMPLOYER_SEARCH, Answer, "inst", "prompt", [WebSearchTool()])
    assert len(seen["capabilities"]) == 1


async def test_the_default_clock_is_utc_so_the_ledger_month_is_a_utc_month() -> None:
    ledger = InMemoryCostLedger()
    gateway = LlmGateway(
        ledger, InMemorySecretReader(), 10.0, model_factory=lambda _s: ScriptedModel({}).model
    )
    assert gateway_module.utc_now().tzinfo is UTC
    await call(gateway)
    assert ledger.entries[0]["month"] == f"{datetime.now(UTC):%Y-%m}"


async def test_a_validation_failure_logs_field_paths_and_types_never_values(
    caplog: pytest.LogCaptureFixture,
) -> None:
    class Strict(BaseModel):
        note: Annotated[str, StringConstraints(max_length=5)]

    secret = "SECRET-VALUE-THAT-IS-TOO-LONG"  # noqa: S105
    scripted = ScriptedModel({"note": secret})
    registry = {EMPLOYER_SEARCH: replace(REGISTRY[EMPLOYER_SEARCH], request_limit=1)}
    gateway = LlmGateway(
        InMemoryCostLedger(),
        InMemorySecretReader(),
        10.0,
        registry=registry,
        model_factory=lambda _s: scripted.model,
    )
    caplog.set_level(logging.WARNING)
    with pytest.raises(LlmError) as raised:
        await gateway.run_with_tools(EMPLOYER_SEARCH, Strict, "inst", "prompt", [WebSearchTool()])
    assert raised.value.reason == "limit"
    assert "note: string_too_long" in caplog.text
    assert "UsageLimitExceeded" in caplog.text
    assert secret not in caplog.text
