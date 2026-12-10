"""Build a transcription engine from a name + optional API key.

Shared by the API (which turns errors into HTTP 400) and the worker (which
rebuilds the engine from the SQS message). Raises ValueError on bad input;
callers translate that however they like.
"""
from __future__ import annotations

import os

from .claude_engine import ClaudeEngine
from .gemini import GeminiEngine
from .mock import MockEngine
from .whisper import WhisperEngine


def build_engine(engine: str, api_key: str | None):
    if engine == "gemini":
        key = api_key or os.environ.get("GEMINI_API_KEY", "")
        if not key:
            raise ValueError("Gemini engine requires an API key.")
        model = os.environ.get("GEMINI_MODEL", "gemini-2.5-flash")
        return GeminiEngine(api_key=key, model=model)
    if engine == "whisper":
        key = api_key or os.environ.get("OPENAI_API_KEY", "")
        if not key:
            raise ValueError("Whisper engine requires an OpenAI API key.")
        return WhisperEngine(api_key=key)
    if engine == "claude":
        key = api_key or os.environ.get("ANTHROPIC_API_KEY", "")
        if not key:
            raise ValueError(
                "Claude engine requires an Anthropic API key from console.anthropic.com."
            )
        model = os.environ.get("CLAUDE_MODEL", "claude-3-5-sonnet-20241022")
        return ClaudeEngine(api_key=key, model=model)
    if engine == "mock":
        return MockEngine()
    raise ValueError(f"Unknown engine '{engine}'.")
