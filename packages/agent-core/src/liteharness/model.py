from pathlib import Path
from typing import Any

import httpx
import openai
from langchain_core.language_models import LanguageModelInput
from langchain_core.messages import AIMessage
from langchain_core.outputs import ChatGenerationChunk, ChatResult
from langchain_openai import ChatOpenAI

from liteharness.config import ModelSettings
from liteharness.provider_adapter import build_openai_config, resolve_model_settings


class CompatibleChatOpenAI(ChatOpenAI):
    """保留 OpenAI 兼容服务在流中返回的思考文字。"""

    def _get_request_payload(
        self,
        input_: LanguageModelInput,
        *,
        stop: list[str] | None = None,
        **kwargs: Any,
    ) -> dict[str, Any]:
        payload = super()._get_request_payload(input_, stop=stop, **kwargs)
        # DeepSeek 思考模式下的工具循环需要回传之前的 reasoning_content。
        messages = self._convert_input(input_).to_messages()
        for message, body in zip(messages, payload.get("messages", [])):
            if isinstance(message, AIMessage):
                reasoning = message.additional_kwargs.get("reasoning_content")
                if isinstance(reasoning, str):
                    body["reasoning_content"] = reasoning
        return payload

    def _create_chat_result(
        self,
        response: dict | openai.BaseModel,
        generation_info: dict | None = None,
    ) -> ChatResult:
        result = super()._create_chat_result(response, generation_info)
        body = response if isinstance(response, dict) else response.model_dump()
        for generation, choice in zip(result.generations, body.get("choices", [])):
            reasoning = choice.get("message", {}).get("reasoning_content")
            if isinstance(reasoning, str):
                generation.message.additional_kwargs["reasoning_content"] = reasoning
        return result

    def _convert_chunk_to_generation_chunk(
        self,
        chunk: dict[str, Any],
        default_chunk_class: type,
        base_generation_info: dict[str, Any] | None,
    ) -> ChatGenerationChunk | None:
        generation = super()._convert_chunk_to_generation_chunk(
            chunk, default_chunk_class, base_generation_info
        )
        choices = chunk.get("choices") or chunk.get("chunk", {}).get("choices", [])
        if generation is not None and choices:
            delta = choices[0].get("delta") or {}
            reasoning = delta.get("reasoning_content")
            if isinstance(reasoning, str):
                generation.message.additional_kwargs["reasoning_content"] = reasoning
        if generation is not None and chunk.get("usage"):
            # LangChain 的通用映射会丢弃 DeepSeek 顶层缓存字段，单独保留原始用量。
            generation.message.response_metadata["token_usage"] = chunk["usage"]
        return generation


def create_model(
    env_file: Path = Path(".env"), *, http_client: httpx.Client | None = None
) -> ChatOpenAI:
    return create_model_from_settings(resolve_model_settings(env_file), http_client=http_client)


def create_model_from_settings(settings: ModelSettings, *, http_client: httpx.Client | None = None) -> ChatOpenAI:
    model_config = build_openai_config(settings)
    options = {"stream_usage": True} if settings.provider in {"openai", "deepseek", "dashscope"} else {}
    if settings.no_auth:
        # Per-request omission avoids changing shared HTTP clients or other providers.
        options["model_kwargs"] = {"extra_headers": {"Authorization": openai.Omit()}}
    return CompatibleChatOpenAI(**model_config, **options, http_client=http_client, timeout=30, max_retries=1)
