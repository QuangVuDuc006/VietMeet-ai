from functools import lru_cache
from pathlib import Path

from pydantic import Field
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

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
