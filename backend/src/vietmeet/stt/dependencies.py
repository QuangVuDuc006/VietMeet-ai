from functools import lru_cache
from pathlib import Path
from typing import Annotated

from fastapi import Depends

from vietmeet.api.core.config import Settings, get_settings
from vietmeet.stt.contracts import ChunkPolicy, VadPolicy
from vietmeet.stt.whisper_service import SpeechToTextService


@lru_cache(maxsize=8)
def _build_speech_to_text_service(
    model_size: str,
    device: str,
    compute_type: str,
    language: str,
    beam_size: int,
    cache_directory: str | None,
    vad_enabled: bool,
    vad_threshold: float,
    vad_min_speech_duration_ms: int,
    vad_min_silence_duration_ms: int,
    vad_speech_pad_ms: int,
    chunk_enabled: bool,
    max_chunk_seconds: float,
    overlap_seconds: float,
) -> SpeechToTextService:
    return SpeechToTextService(
        model_size=model_size,
        device=device,
        compute_type=compute_type,
        language=language,
        beam_size=beam_size,
        model_cache_directory=Path(cache_directory) if cache_directory else None,
        vad_policy=VadPolicy(
            enabled=vad_enabled,
            threshold=vad_threshold,
            min_speech_duration_ms=vad_min_speech_duration_ms,
            min_silence_duration_ms=vad_min_silence_duration_ms,
            speech_pad_ms=vad_speech_pad_ms,
        ),
        chunk_policy=ChunkPolicy(
            enabled=chunk_enabled,
            max_chunk_seconds=max_chunk_seconds,
            overlap_seconds=overlap_seconds,
        ),
    )


def build_speech_to_text_service(settings: Settings) -> SpeechToTextService:
    """Return one lazily loaded service per trusted worker runtime configuration."""
    cache_directory = settings.whisper_model_cache_directory
    return _build_speech_to_text_service(
        settings.whisper_model_size,
        settings.whisper_device,
        settings.whisper_compute_type,
        settings.whisper_language,
        settings.whisper_beam_size,
        str(cache_directory) if cache_directory else None,
        settings.stt_vad_enabled,
        settings.stt_vad_threshold,
        settings.stt_vad_min_speech_duration_ms,
        settings.stt_vad_min_silence_duration_ms,
        settings.stt_vad_speech_pad_ms,
        settings.stt_chunk_enabled,
        settings.stt_max_chunk_seconds,
        settings.stt_chunk_overlap_seconds,
    )


def get_speech_to_text_service(
    settings: Annotated[Settings, Depends(get_settings)],
) -> SpeechToTextService:
    return build_speech_to_text_service(settings)
