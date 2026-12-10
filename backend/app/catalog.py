"""The transcription models users can pick.

`byok` models can be used by anyone who pastes their own provider key; `hosted` models run on our
keys and are offered to Pro subscribers only. To change the list without a code change, point
SUBGEN_MODELS_FILE at a JSON file with the same fields (a list of objects).
"""
from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass
from functools import lru_cache


@dataclass(frozen=True)
class ModelInfo:
    id: str
    label: str
    provider: str        # gemini | openai | demo
    engine: str          # gemini | gemini_transcribe | openai_whisper | mock
    description: str
    byok: bool = True
    hosted: bool = True
    deprecated: bool = False

    def public(self) -> dict:
        return asdict(self)


DEFAULT_MODELS: tuple[ModelInfo, ...] = (
    ModelInfo(
        id="gemini-4-hydrogen",
        label="Gemini 4 Hydrogen",
        provider="gemini",
        engine="gemini",
        description="Google's fast everyday model. Free tier available with your own key.",
    ),
    ModelInfo(
        id="gemini-transcribe-1",
        label="Gemini Transcribe 1",
        provider="gemini",
        engine="gemini_transcribe",
        description="Google's dedicated speech-to-text model with word-level timestamps.",
    ),
    ModelInfo(
        id="gemini-4-neon",
        label="Gemini 4 Neon",
        provider="gemini",
        engine="gemini",
        description="Google's frontier model: slower, best for hard audio.",
    ),
    ModelInfo(
        id="whisper-1",
        label="OpenAI Whisper",
        provider="openai",
        engine="openai_whisper",
        description="OpenAI speech-to-text with segment timestamps. OpenAI retires it on 2027-02-26.",
        deprecated=True,
    ),
    ModelInfo(
        id="demo",
        label="Demo (placeholder text)",
        provider="demo",
        engine="mock",
        description="No key needed. Writes placeholder lines, to try the flow.",
        hosted=False,
    ),
)

KEY_HELP = {
    "gemini": "Gemini API key — free at aistudio.google.com",
    "openai": "OpenAI API key — platform.openai.com",
}


@lru_cache
def models() -> tuple[ModelInfo, ...]:
    path = os.environ.get("SUBGEN_MODELS_FILE")
    if not path:
        return DEFAULT_MODELS
    with open(path, encoding="utf-8") as f:
        return tuple(ModelInfo(**item) for item in json.load(f))


def get_model(model_id: str) -> ModelInfo | None:
    return next((m for m in models() if m.id == model_id), None)
