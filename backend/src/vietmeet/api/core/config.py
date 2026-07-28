from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Application settings loaded from environment variables."""

    app_name: str = "VietMeet AI"
    app_version: str = "0.1.0"
    environment: str = "development"
    database_url: str = Field(
        default="postgresql+psycopg://vietmeet:vietmeet@localhost:5432/vietmeet",
        validation_alias="DATABASE_URL",
    )
    upload_directory: Path = Field(
        default=Path("storage/uploads"),
        validation_alias="UPLOAD_DIRECTORY",
    )
    max_upload_size_bytes: int = Field(
        default=100 * 1024 * 1024,
        gt=0,
        validation_alias="MAX_UPLOAD_SIZE_BYTES",
    )
    ffprobe_binary: str = Field(default="ffprobe", validation_alias="FFPROBE_BINARY")
    ffmpeg_binary: str = Field(default="ffmpeg", validation_alias="FFMPEG_BINARY")
    ffmpeg_timeout_seconds: int = Field(
        default=300,
        gt=0,
        validation_alias="FFMPEG_TIMEOUT_SECONDS",
    )
    processed_audio_directory: Path = Field(
        default=Path("storage/processed"),
        validation_alias="PROCESSED_AUDIO_DIR",
    )
    max_audio_duration_seconds: float = Field(
        default=4 * 60 * 60,
        gt=0,
        validation_alias="MAX_AUDIO_DURATION_SECONDS",
    )
    whisper_model_size: str = Field(
        default="small",
        min_length=1,
        max_length=100,
        validation_alias="WHISPER_MODEL_SIZE",
    )
    whisper_device: Literal["auto", "cpu", "cuda"] = Field(
        default="auto",
        validation_alias="WHISPER_DEVICE",
    )
    whisper_compute_type: Literal["auto", "float16", "int8", "int8_float16", "float32"] = Field(
        default="auto", validation_alias="WHISPER_COMPUTE_TYPE"
    )
    whisper_language: str = Field(
        default="vi",
        min_length=2,
        max_length=10,
        validation_alias="WHISPER_LANGUAGE",
    )
    whisper_beam_size: int = Field(
        default=5,
        ge=1,
        le=20,
        validation_alias="WHISPER_BEAM_SIZE",
    )
    whisper_model_cache_directory: Path | None = Field(
        default=None,
        validation_alias="WHISPER_MODEL_CACHE_DIR",
    )
    whisper_timeout_seconds: int = Field(
        default=1800,
        gt=0,
        validation_alias="WHISPER_TIMEOUT_SECONDS",
    )
    cors_allowed_origins: list[str] = Field(
        default_factory=lambda: [
            "http://localhost:3000",
            "http://127.0.0.1:3000",
            "http://localhost:5173",
            "http://127.0.0.1:5173",
            "http://localhost:8000",
            "http://127.0.0.1:8000",
        ],
        validation_alias="CORS_ALLOWED_ORIGINS",
    )
    stt_vad_enabled: bool = Field(default=True, validation_alias="STT_VAD_ENABLED")
    stt_vad_threshold: float = Field(
        default=0.5,
        ge=0,
        le=1,
        validation_alias="STT_VAD_THRESHOLD",
    )
    stt_vad_min_speech_duration_ms: int = Field(
        default=0,
        ge=0,
        validation_alias="STT_VAD_MIN_SPEECH_DURATION_MS",
    )
    stt_vad_min_silence_duration_ms: int = Field(
        default=2000,
        ge=0,
        validation_alias="STT_VAD_MIN_SILENCE_DURATION_MS",
    )
    stt_vad_speech_pad_ms: int = Field(
        default=400,
        ge=0,
        validation_alias="STT_VAD_SPEECH_PAD_MS",
    )
    stt_chunk_enabled: bool = Field(default=True, validation_alias="STT_CHUNK_ENABLED")
    stt_max_chunk_seconds: float = Field(
        default=300,
        gt=0,
        validation_alias="STT_MAX_CHUNK_SECONDS",
    )
    stt_chunk_overlap_seconds: float = Field(
        default=5,
        ge=0,
        validation_alias="STT_CHUNK_OVERLAP_SECONDS",
    )
    stt_worker_poll_seconds: float = Field(
        default=1,
        gt=0,
        validation_alias="STT_WORKER_POLL_SECONDS",
    )

    @field_validator("whisper_model_cache_directory", mode="before")
    @classmethod
    def empty_cache_directory_is_unset(cls, value: object) -> object:
        if isinstance(value, str) and not value.strip():
            return None
        return value

    @field_validator("cors_allowed_origins")
    @classmethod
    def cors_origins_are_explicit(cls, value: list[str]) -> list[str]:
        origins = [origin.rstrip("/") for origin in value if origin.strip()]
        if not origins or "*" in origins:
            raise ValueError("CORS origins must be an explicit allowlist")
        return origins

    @field_validator("stt_chunk_overlap_seconds")
    @classmethod
    def chunk_overlap_is_below_chunk_size(cls, value: float, info: object) -> float:
        max_seconds = getattr(info, "data", {}).get("stt_max_chunk_seconds", 300)
        if value >= max_seconds:
            raise ValueError("chunk overlap must be less than chunk size")
        return value

    model_config = SettingsConfigDict(
        env_file=(".env", "../.env"),
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
