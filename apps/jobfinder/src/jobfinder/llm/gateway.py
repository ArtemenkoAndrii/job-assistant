"""LLM gateway: model registry, cost ledger, budget guard, provider settings (ADR-0004 point 3).

Every LLM call goes through `LlmGateway.run`. It refuses a call that could pass the monthly cap,
bounds the call (requests, tokens, time), records its cost and logs counts only: never the prompt
or the answer (NFR-P6). Agents get no tools.
"""

import asyncio
import logging
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime

from pydantic_ai import Agent, UsageLimits
from pydantic_ai.models import Model
from pydantic_ai.models.openai import OpenAIResponsesModel, OpenAIResponsesModelSettings
from pydantic_ai.providers.openai import OpenAIProvider
from pydantic_ai.usage import RunUsage

from jobfinder.storage.ledger import CostLedger
from jobfinder.storage.secret_reader import OPENAI_API_KEY, SecretReader

logger = logging.getLogger(__name__)

EXTRACT_PREVIEW = "extract-preview"
EXTRACT_SEARCH = "extract-search"
EXTRACT_VACANCY = "extract-vacancy"
JUDGE_FIT = "judge-fit"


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

    def worst_case(self) -> float:
        """The most one call can cost: every allowed token billed as output."""
        return self.total_tokens_limit * self.output_price / 1_000_000

    def cost(self, input_tokens: int, output_tokens: int) -> float:
        return (input_tokens * self.input_price + output_tokens * self.output_price) / 1_000_000

    def model_settings(self) -> OpenAIResponsesModelSettings:
        # Responses are not stored by the provider (NFR-P5); reasoning tokens are billed as output.
        return OpenAIResponsesModelSettings(
            openai_store=False,
            openai_reasoning_effort=self.effort,  # pyright: ignore[reportArgumentType]
        )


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
}


class BudgetExceeded(Exception):
    """The monthly cap would be passed; the call was not made (NFR-C4)."""


class LlmError(Exception):
    """A call failed. `reason` is `timeout`, `model_error` or `invalid_output`; no content."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


ModelFactory = Callable[[StepConfig], Model]


def build_openai_model(step: StepConfig, api_key: str) -> Model:
    return OpenAIResponsesModel(step.model, provider=OpenAIProvider(api_key=api_key))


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
        month = f"{self._clock():%Y-%m}"
        spent = await asyncio.to_thread(self._ledger.month_total, month)
        if spent + config.worst_case() > self._cap:
            logger.warning("llm budget guard refused step=%s", step)
            raise BudgetExceeded(step)

        # No tools; tracing is off by default and nothing enables it (NFR-P5).
        agent = Agent(
            self._model_factory(config),
            output_type=output_type,
            instructions=instructions,
            model_settings=config.model_settings(),
        )
        usage = RunUsage()
        limits = UsageLimits(
            request_limit=config.request_limit, total_tokens_limit=config.total_tokens_limit
        )
        started = time.monotonic()
        try:
            async with asyncio.timeout(config.timeout_seconds):
                result = await agent.run(prompt, usage_limits=limits, usage=usage)
        except TimeoutError:
            raise LlmError("timeout") from None
        except Exception as exc:  # a library error message may carry prompt or answer text
            reason = (
                "invalid_output"
                if type(exc).__name__ == "UnexpectedModelBehavior"
                else "model_error"
            )
            logger.warning("llm call failed step=%s error=%s", step, type(exc).__name__)
            raise LlmError(reason) from None
        finally:
            await self._record(config, step, month, usage, time.monotonic() - started)
        return result.output

    async def _record(
        self, config: StepConfig, step: str, month: str, usage: RunUsage, seconds: float
    ) -> None:
        if not (usage.input_tokens or usage.output_tokens):
            return
        cost = config.cost(usage.input_tokens, usage.output_tokens)
        self.cost_by_step[step] = self.cost_by_step.get(step, 0.0) + cost
        await asyncio.to_thread(
            self._ledger.add, month, step, usage.input_tokens, usage.output_tokens, cost
        )
        logger.info(
            "llm call step=%s input_tokens=%d output_tokens=%d cost_usd=%.6f seconds=%.1f",
            step,
            usage.input_tokens,
            usage.output_tokens,
            cost,
            seconds,
        )
