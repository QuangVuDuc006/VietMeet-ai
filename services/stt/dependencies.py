from functools import lru_cache
from pathlib import Path
from typing import Annotated

from fastapi import Depends

from apps.api.core.config import Settings, get_settings
from services.stt.whisper_service import SpeechToTextService


@lru_cache(maxsize=8)
def _build_speech_to_text_service(
    model_size: str,
    device: str,
    compute_type: str,
    language: str,
    beam_size: int,
    cache_directory: str | None,
) -> SpeechToTextService:
    return SpeechToTextService(
        model_size=model_size,
        device=device,
        compute_type=compute_type,
        language=language,
        beam_size=beam_size,
        model_cache_directory=Path(cache_directory) if cache_directory else None,
    )


def get_speech_to_text_service(
    settings: Annotated[Settings, Depends(get_settings)],
) -> SpeechToTextService:
    """Return one lazily loaded service per trusted runtime configuration."""

    cache_directory = settings.whisper_model_cache_directory
    return _build_speech_to_text_service(
        settings.whisper_model_size,
        settings.whisper_device,
        settings.whisper_compute_type,
        settings.whisper_language,
        settings.whisper_beam_size,
        str(cache_directory) if cache_directory else None,
    )
