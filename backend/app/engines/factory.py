"""Build the engine for a catalog model with a resolved API key."""
from __future__ import annotations

from ..catalog import get_model
from .base import EngineError
from .gemini import GeminiEngine
from .gemini_transcribe import GeminiTranscribeEngine
from .mock import MockEngine
from .openai_whisper import WhisperEngine


def build_engine(model_id: str, api_key: str | None):
    model = get_model(model_id)
    if model is None:
        raise EngineError(f"Unknown model '{model_id}'.", permanent=True)
    if model.engine == "mock":
        return MockEngine()
    if not api_key:
        raise EngineError(f"{model.label} needs an API key.", permanent=True)
    if model.engine == "gemini":
        return GeminiEngine(api_key=api_key, model=model.id)
    if model.engine == "gemini_transcribe":
        return GeminiTranscribeEngine(api_key=api_key, model=model.id)
    if model.engine == "openai_whisper":
        return WhisperEngine(api_key=api_key, model=model.id)
    raise EngineError(f"Model '{model_id}' has an unknown engine '{model.engine}'.", permanent=True)
