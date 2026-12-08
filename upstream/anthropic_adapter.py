#!/usr/bin/env python3
"""
Anthropic Upstream Adapter - Streaming and non-streaming chat completions.
"""

import logging
import os
import time
from typing import AsyncGenerator, Optional

import httpx
from pydantic import BaseModel

logger = logging.getLogger(__name__)

# Load configuration
ANTHROPIC_API_KEY = os.getenv("ANTHROPIC_API_KEY", "")
ANTHROPIC_API_BASE = os.getenv("ANTHROPIC_API_BASE", "https://api.anthropic.com/v1/messages")
ANTHROPIC_MODEL = os.getenv("ANTHROPIC_MODEL", "claude-3-opus-20240229")
ANTHROPIC_TIMEOUT = int(os.getenv("ANTHROPIC_TIMEOUT", "60"))


class Message(BaseModel):
    """Anthropic message."""

    role: str
    content: str


class MessageContentBlock(BaseModel):
    """Anthropic message content block."""

    type: str
    text: Optional[str] = None


class AnthropicRequest(BaseModel):
    """Anthropic chat completion request."""

    model: str
    max_tokens: int = 4096
    messages: list[Message]
    stream: bool = False
    temperature: Optional[float] = None


class AnthropicResponse(BaseModel):
    """Anthropic chat completion response."""

    id: str
    type: str = "message"
    role: str = "assistant"
    content: list
    model: str
    stop_reason: Optional[str] = None
    usage: dict


async def stream_chat_completion(
    request: AnthropicRequest,
    api_key: str = ANTHROPIC_API_KEY,
    api_base: str = ANTHROPIC_API_BASE,
    model: str = ANTHROPIC_MODEL,
    timeout: int = ANTHROPIC_TIMEOUT,
) -> AsyncGenerator[str, None]:
    """
    Stream chat completion from Anthropic API.

    Args:
        request: Chat completion request
        api_key: Anthropic API key
        api_base: Anthropic API base URL
        model: Model name
        timeout: Request timeout in seconds

    Yields:
        Server-Sent Events (SSE) formatted strings
    """
    headers = {
        "x-api-key": api_key,
        "anthropic-version": "2023-06-01",
        "content-type": "application/json",
    }

    payload = {
        "model": model,
        "max_tokens": request.max_tokens,
        "messages": [
            {
                "role": msg.role,
                "content": msg.content,
            }
            for msg in request.messages
        ],
        "stream": True,
    }

    if request.temperature is not None:
        payload["temperature"] = request.temperature

    async with httpx.AsyncClient(timeout=timeout) as client:
        async with client.stream(
            "POST",
            api_base,
            headers=headers,
            json=payload,
        ) as response:
            if response.status_code != 200:
                error_text = await response.aread()
                logger.error(f"Anthropic API error: {response.status_code} - {error_text}")
                raise Exception(f"Anthropic API error: {response.status_code}")

            async for line in response.aiter_lines():
                if line.startswith("data: "):
                    data = line[6:]  # Remove "data: " prefix

                    if data == "[DONE]":
                        yield f"data: {data}\n\n"
                        break

                    try:
                        import json

                        chunk = json.loads(data)

                        # Convert Anthropic stream format to OpenAI-compatible format
                        # This is a simplified conversion
                        if chunk.get("type") == "content_block_delta":
                            content_delta = chunk.get("delta", {})
                            if content_delta.get("type") == "text_delta":
                                # Convert to OpenAI chunk format
                                openai_chunk = {
                                    "id": "chatcmpl-" + str(int(time.time() * 1000)),
                                    "object": "chat.completion.chunk",
                                    "created": int(time.time()),
                                    "model": model,
                                    "choices": [
                                        {
                                            "index": 0,
                                            "delta": {"content": content_delta.get("text", "")},
                                            "finish_reason": None,
                                        }
                                    ],
                                }
                                yield f"data: {json.dumps(openai_chunk)}\n\n"

                    except json.JSONDecodeError as e:
                        logger.warning(f"Failed to parse SSE chunk: {data}")


async def chat_completion(
    request: AnthropicRequest,
    api_key: str = ANTHROPIC_API_KEY,
    api_base: str = ANTHROPIC_API_BASE,
    model: str = ANTHROPIC_MODEL,
    timeout: int = ANTHROPIC_TIMEOUT,
) -> AnthropicResponse:
    """
    Non-streaming chat completion from Anthropic API.

    Args:
        request: Chat completion request
        api_key: Anthropic API key
        api_base: Anthropic API base URL
        model: Model name
        timeout: Request timeout in seconds

    Returns:
        Chat completion response
    """
    headers = {
        "x-api-key": api_key,
        "anthropic-version": "2023-06-01",
        "content-type": "application/json",
    }

    payload = {
        "model": model,
        "max_tokens": request.max_tokens,
        "messages": [
            {
                "role": msg.role,
                "content": msg.content,
            }
            for msg in request.messages
        ],
        "stream": False,
    }

    if request.temperature is not None:
        payload["temperature"] = request.temperature

    async with httpx.AsyncClient(timeout=timeout) as client:
        response = await client.post(
            api_base,
            headers=headers,
            json=payload,
        )

        if response.status_code != 200:
            error_text = await response.aread()
            logger.error(f"Anthropic API error: {response.status_code} - {error_text}")
            raise Exception(f"Anthropic API error: {response.status_code}")

        import json

        data = response.json()

        # Convert Anthropic response to OpenAI-compatible format
        content_blocks = data.get("content", [])

        return AnthropicResponse(
            id=data.get("id", ""),
            type=data.get("type", "message"),
            role="assistant",
            content=content_blocks,
            model=data.get("model", model),
            stop_reason=data.get("stop_reason"),
            usage=data.get("usage", {}),
        )


async def adapt_chat_completion(
    request: AnthropicRequest,
    stream: bool = False,
) -> AsyncGenerator[str, None] | AnthropicResponse:
    """
    Adapt chat completion request to Anthropic API.

    Args:
        request: Chat completion request
        stream: Whether to stream the response

    Yields:
        Streaming response or returns non-streaming response
    """
    if stream:
        return await stream_chat_completion(request)
    else:
        return await chat_completion(request)


def get_anthropic_client():
    """Get Anthropic API client (for testing)."""
    return httpx.AsyncClient(timeout=ANTHROPIC_TIMEOUT)
