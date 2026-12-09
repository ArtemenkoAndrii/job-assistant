"""LLM gateway: model registry, cost ledger, budget guard, provider settings (ADR-0004 point 3).

Every LLM call goes through `LlmGateway.run` or `.run_with_tools`. Both refuse a call that could
pass the monthly cap, bound the call (requests, tokens, time), record its cost and log counts
only: never the prompt or the answer (NFR-P6). `run` gives the agent no tools; `run_with_tools`
gives it only the native tools passed in (#28 R3: the provider's own hosted `WebSearch`, never a
function tool), and also reports how many of the provider's own tool calls were actually made and
which source URLs they returned (#28 R4, R7, ADR-0016).
"""

import asyncio
import logging
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, cast

from pydantic_ai import (
    Agent,
    AgentRunResult,
    NativeOutput,
    UsageLimits,
    WebSearchTool,
    capture_run_messages,
)
from pydantic_ai.capabilities import NativeTool
from pydantic_ai.messages import ModelMessage, NativeToolReturnPart
from pydantic_ai.models import Model
from pydantic_ai.models.openai import OpenAIResponsesModel, OpenAIResponsesModelSettings
from pydantic_ai.native_tools import AbstractNativeTool
from pydantic_ai.providers.openai import OpenAIProvider
from pydantic_ai.usage import RunUsage

from jobfinder.storage.ledger import CostLedger
from jobfinder.storage.secret_reader import OPENAI_API_KEY, SecretReader

logger = logging.getLogger(__name__)

EXTRACT_PREVIEW = "extract-preview"
EXTRACT_SEARCH = "extract-search"
EXTRACT_VACANCY = "extract-vacancy"
JUDGE_FIT = "judge-fit"
EMPLOYER_SEARCH = "employer-search"
DOSSIER_SYNTHESIS = "dossier-synthesis"
TAILOR_RESUME = "tailor-resume"
REVIEW_RESUME = "review-resume"


def utc_now() -> datetime:
    """The ledger month is a UTC month, whatever the server's time zone."""
    return datetime.now(UTC)


@dataclass(frozen=True)
class StepConfig:
    model: str
    effort: str
    request_limit: int
    total_tokens_limit: int
    timeout_seconds: float
    input_price: float  # USD per 1M tokens
    output_price: float  # USD per 1M tokens
    tool_fee_usd: float = 0.0  # a hosted tool's own flat fee, charged per actual call (#28 R7)
    extra_settings: dict[str, Any] = field(default_factory=dict[str, Any])  # merged into settings

    def worst_case(self) -> float:
        """The most one call can cost: every allowed token billed as output, plus one tool fee
        (#28 R7: `max_tool_calls` caps a native tool's own calls at one per request)."""
        return self.total_tokens_limit * self.output_price / 1_000_000 + self.tool_fee_usd

    def cost(self, input_tokens: int, output_tokens: int, tool_calls: int = 0) -> float:
        tokens = (input_tokens * self.input_price + output_tokens * self.output_price) / 1_000_000
        return tokens + tool_calls * self.tool_fee_usd

    def model_settings(self) -> OpenAIResponsesModelSettings:
        # Responses are not stored by the provider (NFR-P5); reasoning tokens are billed as output.
        settings: dict[str, Any] = {
            "openai_store": False,
            "openai_reasoning_effort": self.effort,
            **self.extra_settings,
        }
        return cast(OpenAIResponsesModelSettings, settings)


# Prices and ceilings: spike #3 (docs/spikes/llm-cost.md) and ADR-0004 point 4.
REGISTRY: dict[str, StepConfig] = {
    EXTRACT_PREVIEW: StepConfig(
        model="gpt-6-luna",
        effort="low",
        request_limit=3,
        total_tokens_limit=30_000,
        timeout_seconds=25.0,
        input_price=0.10,
        output_price=0.50,
    ),
    EXTRACT_SEARCH: StepConfig(
        model="gpt-6-luna",
        effort="low",
        request_limit=3,
        total_tokens_limit=60_000,
        timeout_seconds=25.0,
        input_price=0.10,
        output_price=0.50,
    ),
    EXTRACT_VACANCY: StepConfig(
        model="gpt-6-luna",
        effort="low",
        request_limit=3,
        total_tokens_limit=40_000,
        timeout_seconds=45.0,
        input_price=0.10,
        output_price=0.50,
    ),
    JUDGE_FIT: StepConfig(
        model="gpt-6-luna",
        effort="low",
        request_limit=3,
        total_tokens_limit=15_000,
        timeout_seconds=25.0,
        input_price=0.10,
        output_price=0.50,
    ),
    # Generous on purpose (ADR-0016): search sources count as input tokens and a search often
    # takes 10-20s; a limit hit is an `LlmError` counting toward #28 R10's two-failure rule.
    EMPLOYER_SEARCH: StepConfig(
        model="gpt-6-luna",
        effort="low",
        # One run = one provider request = at most one search: `max_tool_calls` is per request.
        request_limit=1,
        total_tokens_limit=40_000,
        timeout_seconds=60.0,
        input_price=0.10,
        output_price=0.50,
        tool_fee_usd=0.01,
        extra_settings={
            "extra_body": {"max_tool_calls": 1, "tool_choice": "required"},
            "openai_include_web_search_sources": True,
        },
    ),
    DOSSIER_SYNTHESIS: StepConfig(
        model="gpt-6-luna",
        effort="low",
        request_limit=3,
        total_tokens_limit=6_000,
        timeout_seconds=25.0,
        input_price=0.10,
        output_price=0.50,
    ),
    # Medium effort for both (ADR-0004, spike #3: the added-skill rule is where a lower effort
    # over-added). The review is on the stronger model because it is the safety net for NFR-Q1;
    # its worst case, ~$0.30, is what the budget guard reserves (#29 plan).
    TAILOR_RESUME: StepConfig(
        model="gpt-6-luna",
        effort="medium",
        request_limit=3,
        total_tokens_limit=30_000,
        timeout_seconds=90.0,
        input_price=0.10,
        output_price=0.50,
    ),
    REVIEW_RESUME: StepConfig(
        model="gpt-6.2-sol",
        effort="medium",
        request_limit=3,
        total_tokens_limit=30_000,
        timeout_seconds=90.0,
        input_price=2.00,
        output_price=10.00,
    ),
}


class BudgetExceeded(Exception):
    """The monthly cap would be passed; the call was not made (NFR-C4)."""


class LlmError(Exception):
    """A call failed. `reason`: timeout, limit, model_error or invalid_output; no content."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


ModelFactory = Callable[[StepConfig], Model]


def build_openai_model(step: StepConfig, api_key: str) -> Model:
    return OpenAIResponsesModel(step.model, provider=OpenAIProvider(api_key=api_key))


@dataclass(frozen=True)
class ToolCallResult[T]:
    """`run_with_tools`'s answer: the output, plus what the provider's own tool calls did."""

    output: T
    search_urls: frozenset[str]  # every URL a `web_search` call actually returned (#28 R4)
    search_calls: int  # how many `web_search` calls were actually made (#28 R7), not assumed
    model_requests: int = 1  # provider requests the run made (`usage.requests`), for the smoke


def _failed_fields(messages: Sequence[ModelMessage]) -> str:
    """For a schema-validation failure: ` fields=[path: error_type, ...]`, paths and error types
    only, never a value (NFR-P6). Empty when the run had no validation retry."""
    found: list[str] = []
    for message in messages:
        for part in message.parts:
            content = getattr(part, "content", None)
            if not isinstance(content, list):
                continue
            for item in cast(list[Any], content):
                if isinstance(item, dict) and "loc" in item and "type" in item:
                    detail = cast(dict[str, Any], item)
                    path = ".".join(str(p) for p in detail["loc"])
                    found.append(f"{path}: {detail['type']}")
    return f" fields=[{', '.join(found[:10])}]" if found else ""


def _web_search_returns(result: AgentRunResult[Any]) -> list[NativeToolReturnPart]:
    """Every `web_search`-kind return part in a run's new messages, independent of the cap asked."""
    return [
        part
        for message in result.new_messages()
        for part in message.parts
        if isinstance(part, NativeToolReturnPart) and part.tool_name == WebSearchTool.kind
    ]


def _source_urls(part: NativeToolReturnPart) -> list[str]:
    """The URLs a `web_search` return part's own `sources` list actually names (#28 R4)."""
    content: Any = part.content
    if not isinstance(content, dict):
        return []
    sources: Any = cast("dict[str, Any]", content).get("sources")
    if not isinstance(sources, list):
        return []
    urls: list[str] = []
    for source in cast("list[Any]", sources):
        if not isinstance(source, dict):
            continue
        url: Any = cast("dict[str, Any]", source).get("url")
        if isinstance(url, str):
            urls.append(url)
    return urls


class LlmGateway:
    def __init__(
        self,
        ledger: CostLedger,
        secrets: SecretReader,
        cap_usd: float,
        *,
        clock: Callable[[], datetime] = utc_now,
        model_factory: ModelFactory | None = None,
        registry: dict[str, StepConfig] | None = None,
    ) -> None:
        self._ledger = ledger
        self._secrets = secrets
        self._cap = cap_usd
        self._clock = clock
        self._model_factory = model_factory or self.openai_model
        self._registry = registry or REGISTRY
        self._api_key: str | None = None
        self.cost_by_step: dict[str, float] = {}  # this gateway's spend, for the run (NFR-C3)

    def openai_model(self, step: StepConfig) -> Model:
        if self._api_key is None:
            self._api_key = self._secrets.read(OPENAI_API_KEY)
        return build_openai_model(step, self._api_key)

    async def run[T](self, step: str, output_type: type[T], instructions: str, prompt: str) -> T:
        config = self._registry[step]
        result, _ = await self._call_agent(config, step, output_type, instructions, prompt)
        return result.output

    async def run_with_tools[T](
        self,
        step: str,
        output_type: type[T],
        instructions: str,
        prompt: str,
        tools: Sequence[AbstractNativeTool],
    ) -> ToolCallResult[T]:
        config = self._registry[step]
        # NativeOutput (JSON-schema response format) keeps the answer out of a `final_result`
        # function tool: web_search is then the only tool, so `tool_choice: required` can only be
        # met by searching (#28, PR #111).
        result, tool_calls = await self._call_agent(
            config, step, NativeOutput(output_type), instructions, prompt, native_tools=tools
        )
        search_urls = {url for part in _web_search_returns(result) for url in _source_urls(part)}
        return ToolCallResult(
            result.output, frozenset(search_urls), tool_calls, result.usage.requests
        )

    async def _call_agent[T](
        self,
        config: StepConfig,
        step: str,
        output_type: type[T] | NativeOutput[T],
        instructions: str,
        prompt: str,
        *,
        native_tools: Sequence[AbstractNativeTool] = (),
    ) -> tuple[AgentRunResult[T], int]:
        """Budget guard, the agent call, timeout/exception mapping and cost recording, shared by
        `run` and `run_with_tools`; returns the raw result plus the actual `web_search` call count.
        """
        month = f"{self._clock():%Y-%m}"
        spent = await asyncio.to_thread(self._ledger.month_total, month)
        if spent + config.worst_case() > self._cap:
            logger.warning("llm budget guard refused step=%s", step)
            raise BudgetExceeded(step)

        agent_kwargs: dict[str, Any] = {}
        if native_tools:
            agent_kwargs["capabilities"] = [NativeTool(tool) for tool in native_tools]
        # No function tools, no tracing (tracing is off by default and nothing enables it, NFR-P5).
        agent = Agent(
            self._model_factory(config),
            output_type=output_type,
            instructions=instructions,
            model_settings=config.model_settings(),
            **agent_kwargs,
        )
        usage = RunUsage()
        limits = UsageLimits(
            request_limit=config.request_limit, total_tokens_limit=config.total_tokens_limit
        )
        started = time.monotonic()
        tool_calls = 0
        messages: list[ModelMessage] = []
        try:
            with capture_run_messages() as messages:
                async with asyncio.timeout(config.timeout_seconds):
                    result = await agent.run(prompt, usage_limits=limits, usage=usage)
        except TimeoutError:
            # A native tool's own call may already have reached the provider (#28 R7); charge its
            # fee once, the most `max_tool_calls` could have let happen, even though the overall
            # call then failed and `result` was never produced to count real tool-call parts from.
            tool_calls = 1 if native_tools else 0
            raise LlmError("timeout") from None
        except Exception as exc:  # a library error message may carry prompt or answer text
            tool_calls = 1 if native_tools else 0
            reason = {
                "UnexpectedModelBehavior": "invalid_output",
                "UsageLimitExceeded": "limit",
            }.get(type(exc).__name__, "model_error")
            logger.warning(
                "llm call failed step=%s error=%s%s",
                step,
                type(exc).__name__,
                _failed_fields(messages),
            )
            raise LlmError(reason) from None
        else:
            tool_calls = len(_web_search_returns(result))
        finally:
            await self._record(config, step, month, usage, time.monotonic() - started, tool_calls)
        return result, tool_calls

    async def _record(
        self,
        config: StepConfig,
        step: str,
        month: str,
        usage: RunUsage,
        seconds: float,
        tool_calls: int = 0,
    ) -> None:
        if not (usage.input_tokens or usage.output_tokens or tool_calls):
            return
        cost = config.cost(usage.input_tokens, usage.output_tokens, tool_calls)
        self.cost_by_step[step] = self.cost_by_step.get(step, 0.0) + cost
        await asyncio.to_thread(
            self._ledger.add, month, step, usage.input_tokens, usage.output_tokens, cost
        )
        logger.info(
            "llm call step=%s input_tokens=%d output_tokens=%d tool_calls=%d cost_usd=%.6f "
            "seconds=%.1f",
            step,
            usage.input_tokens,
            usage.output_tokens,
            tool_calls,
            cost,
            seconds,
        )
