#!/usr/bin/env python3
"""
Gemini Upstream Adapter - Basic chat completions.
Note: Full streaming support requires Google AI SDK.
"""

import logging
import os
import time
from typing import AsyncGenerator, Optional

import httpx
from pydantic import BaseModel

logger = logging.getLogger(__name__)

# Load configuration
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "")
GEMINI_API_BASE = os.getenv(
    "GEMINI_API_BASE", "https://generativelanguage.googleapis.com/v1beta/models"
)
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-pro")
GEMINI_TIMEOUT = int(os.getenv("GEMINI_TIMEOUT", "60"))


class Message(BaseModel):
    """Gemini message."""

    role: str
    content: str


class GeminiRequest(BaseModel):
    """Gemini chat completion request."""

    model: str
    contents: list[Message]
    stream: bool = False
    temperature: Optional[float] = None


class GeminiResponse(BaseModel):
    """Gemini chat completion response."""

    candidates: list
    usage_metadata: dict


async def chat_completion(
    request: GeminiRequest,
    api_key: str = GEMINI_API_KEY,
    api_base: str = GEMINI_API_BASE,
    model: str = GEMINI_MODEL,
    timeout: int = GEMINI_TIMEOUT,
) -> GeminiResponse:
    """
    Non-streaming chat completion from Gemini API.

    Args:
        request: Chat completion request
        api_key: Gemini API key
        api_base: Gemini API base URL
        model: Model name
        timeout: Request timeout in seconds

    Returns:
        Chat completion response
    """
    headers = {
        "x-goog-api-key": api_key,
        "Content-Type": "application/json",
    }

    payload = {
        "contents": [
            {
                "role": msg.role,
                "parts": [{"text": msg.content}],
            }
            for msg in request.contents
        ],
        "temperature": request.temperature or 0.7,
    }

    async with httpx.AsyncClient(timeout=timeout) as client:
        response = await client.post(
            f"{api_base}/{model}:generateContent",
            headers=headers,
            json=payload,
        )

        if response.status_code != 200:
            error_text = await response.aread()
            logger.error(f"Gemini API error: {response.status_code} - {error_text}")
            raise Exception(f"Gemini API error: {response.status_code}")

        import json

        data = response.json()

        return GeminiResponse(
            candidates=data.get("candidates", []),
            usage_metadata=data.get("usageMetadata", {}),
        )


async def adapt_chat_completion(
    request: GeminiRequest,
    stream: bool = False,
) -> AsyncGenerator[str, None] | GeminiResponse:
    """
    Adapt chat completion request to Gemini API.

    Args:
        request: Chat completion request
        stream: Whether to stream the response (not supported in basic implementation)

    Yields:
        Streaming response or returns non-streaming response
    """
    if stream:
        logger.warning("Streaming not supported in basic Gemini adapter")
        # In production, implement streaming using Google AI SDK
        return await chat_completion(request)
    else:
        return await chat_completion(request)


def get_gemini_client():
    """Get Gemini API client (for testing)."""
    return httpx.AsyncClient(timeout=GEMINI_TIMEOUT)
