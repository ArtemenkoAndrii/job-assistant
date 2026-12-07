"""A scripted model for tests: answers an agent's output tool, records every call (NFR-M5)."""

import asyncio
import json
from collections.abc import Callable
from typing import Any

from pydantic import BaseModel
from pydantic_ai.messages import ModelMessage, ModelResponse, TextPart, ToolCallPart
from pydantic_ai.models.function import AgentInfo, FunctionModel
from pydantic_ai.usage import RequestUsage


class ScriptedModel:
    """`.model` is a `FunctionModel`; `.calls` holds the `AgentInfo` and prompt of each request."""

    def __init__(
        self,
        answer: BaseModel | dict[str, Any] | Callable[[str], dict[str, Any]] | None = None,
        *,
        input_tokens: int = 100,
        output_tokens: int = 50,
        delay: float = 0.0,
        fail: Exception | None = None,
    ) -> None:
        self.answer = answer if answer is not None else {}
        self.input_tokens = input_tokens
        self.output_tokens = output_tokens
        self.delay = delay
        self.fail = fail
        self.calls: list[AgentInfo] = []
        self.prompts: list[str] = []
        self.model = FunctionModel(self._respond)

    async def _respond(self, messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        self.calls.append(info)
        self.prompts.append(_text_of(messages))
        if self.delay:
            await asyncio.sleep(self.delay)
        if self.fail:
            raise self.fail
        answer = self.answer
        if callable(answer):
            answer = answer(self.prompts[-1])
        elif isinstance(answer, BaseModel):
            answer = answer.model_dump(mode="json")
        # NativeOutput requests carry no output tool: the answer is JSON text.
        part = (
            ToolCallPart(info.output_tools[0].name, answer)
            if info.output_tools
            else TextPart(json.dumps(answer))
        )
        return ModelResponse(
            parts=[part],
            usage=RequestUsage(input_tokens=self.input_tokens, output_tokens=self.output_tokens),
        )


def _text_of(messages: list[ModelMessage]) -> str:
    return "\n".join(str(getattr(part, "content", "")) for m in messages for part in m.parts)
