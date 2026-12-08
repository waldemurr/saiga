#!/usr/bin/env python3
"""
OpenAI Upstream Adapter - Streaming and non-streaming chat completions.
"""

import logging
import os
import time
from typing import AsyncGenerator, Optional

import httpx
from pydantic import BaseModel

logger = logging.getLogger(__name__)

# Load configuration
OPENAI_API_KEY = os.getenv("OPENAI_API_KEY", "")
OPENAI_API_BASE = os.getenv("OPENAI_API_BASE", "https://api.openai.com/v1")
OPENAI_MODEL = os.getenv("OPENAI_MODEL", "gpt-3.5-turbo")
OPENAI_TIMEOUT = int(os.getenv("OPENAI_TIMEOUT", "30"))


class ChatCompletionRequest(BaseModel):
    """OpenAI chat completion request (adapted from OpenAI API)."""

    model: str
    messages: list
    stream: bool = False
    temperature: Optional[float] = None
    max_tokens: Optional[int] = None


class ChatCompletionResponse(BaseModel):
    """OpenAI chat completion response."""

    id: str
    object: str = "chat.completion"
    created: int
    model: str
    choices: list
    usage: dict


async def stream_chat_completion(
    request: ChatCompletionRequest,
    api_key: str = OPENAI_API_KEY,
    api_base: str = OPENAI_API_BASE,
    model: str = OPENAI_MODEL,
    timeout: int = OPENAI_TIMEOUT,
) -> AsyncGenerator[str, None]:
    """
    Stream chat completion from OpenAI API.

    Args:
        request: Chat completion request
        api_key: OpenAI API key
        api_base: OpenAI API base URL
        model: Model name
        timeout: Request timeout in seconds

    Yields:
        Server-Sent Events (SSE) formatted strings
    """
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    }

    payload = {
        "model": model,
        "messages": request.messages,
        "stream": True,
    }

    if request.temperature is not None:
        payload["temperature"] = request.temperature
    if request.max_tokens is not None:
        payload["max_tokens"] = request.max_tokens

    async with httpx.AsyncClient(timeout=timeout) as client:
        async with client.stream(
            "POST",
            f"{api_base}/chat/completions",
            headers=headers,
            json=payload,
        ) as response:
            if response.status_code != 200:
                error_text = await response.aread()
                logger.error(f"OpenAI API error: {response.status_code} - {error_text}")
                raise Exception(f"OpenAI API error: {response.status_code}")

            async for line in response.aiter_lines():
                if line.startswith("data: "):
                    data = line[6:]  # Remove "data: " prefix

                    if data == "[DONE]":
                        yield f"data: {data}\n\n"
                        break

                    try:
                        import json

                        chunk = json.loads(data)
                        yield f"data: {json.dumps(chunk)}\n\n"
                    except json.JSONDecodeError as e:
                        logger.warning(f"Failed to parse SSE chunk: {data}")


async def chat_completion(
    request: ChatCompletionRequest,
    api_key: str = OPENAI_API_KEY,
    api_base: str = OPENAI_API_BASE,
    model: str = OPENAI_MODEL,
    timeout: int = OPENAI_TIMEOUT,
) -> ChatCompletionResponse:
    """
    Non-streaming chat completion from OpenAI API.

    Args:
        request: Chat completion request
        api_key: OpenAI API key
        api_base: OpenAI API base URL
        model: Model name
        timeout: Request timeout in seconds

    Returns:
        Chat completion response
    """
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    }

    payload = {
        "model": model,
        "messages": request.messages,
        "stream": False,
    }

    if request.temperature is not None:
        payload["temperature"] = request.temperature
    if request.max_tokens is not None:
        payload["max_tokens"] = request.max_tokens

    async with httpx.AsyncClient(timeout=timeout) as client:
        response = await client.post(
            f"{api_base}/chat/completions",
            headers=headers,
            json=payload,
        )

        if response.status_code != 200:
            error_text = await response.aread()
            logger.error(f"OpenAI API error: {response.status_code} - {error_text}")
            raise Exception(f"OpenAI API error: {response.status_code}")

        import json

        data = response.json()

        return ChatCompletionResponse(
            id=data.get("id", ""),
            object=data.get("object", "chat.completion"),
            created=data.get("created", int(time.time())),
            model=data.get("model", model),
            choices=data.get("choices", []),
            usage=data.get("usage", {}),
        )


async def adapt_chat_completion(
    request: ChatCompletionRequest,
    stream: bool = False,
) -> AsyncGenerator[str, None] | ChatCompletionResponse:
    """
    Adapt chat completion request to OpenAI API.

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


def get_openai_client():
    """Get OpenAI API client (for testing)."""
    return httpx.AsyncClient(timeout=OPENAI_TIMEOUT)
