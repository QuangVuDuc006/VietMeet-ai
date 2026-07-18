from pathlib import Path

from apps.api.core.config import get_settings


def test_settings_load_database_url_from_environment(monkeypatch) -> None:
    database_url = "postgresql+psycopg://test_user:test_password@db:5432/vietmeet_test"
    monkeypatch.setenv("DATABASE_URL", database_url)
    get_settings.cache_clear()

    try:
        assert get_settings().database_url == database_url
        assert get_settings() is get_settings()
    finally:
        get_settings.cache_clear()


def test_upload_settings_load_from_environment(monkeypatch, tmp_path: Path) -> None:
    upload_directory = tmp_path / "audio"
    monkeypatch.setenv("UPLOAD_DIRECTORY", str(upload_directory))
    monkeypatch.setenv("MAX_UPLOAD_SIZE_BYTES", "2048")
    monkeypatch.setenv("FFPROBE_BINARY", "custom-ffprobe")
    monkeypatch.setenv("FFMPEG_BINARY", "custom-ffmpeg")
    monkeypatch.setenv("FFMPEG_TIMEOUT_SECONDS", "42")
    monkeypatch.setenv("PROCESSED_AUDIO_DIR", str(tmp_path / "processed"))
    monkeypatch.setenv("MAX_AUDIO_DURATION_SECONDS", "7200")
    get_settings.cache_clear()

    try:
        settings = get_settings()
        assert settings.upload_directory == upload_directory
        assert settings.max_upload_size_bytes == 2048
        assert settings.ffprobe_binary == "custom-ffprobe"
        assert settings.ffmpeg_binary == "custom-ffmpeg"
        assert settings.ffmpeg_timeout_seconds == 42
        assert settings.processed_audio_directory == tmp_path / "processed"
        assert settings.max_audio_duration_seconds == 7200
    finally:
        get_settings.cache_clear()


def test_whisper_settings_load_from_environment(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setenv("WHISPER_MODEL_SIZE", "base")
    monkeypatch.setenv("WHISPER_DEVICE", "cuda")
    monkeypatch.setenv("WHISPER_COMPUTE_TYPE", "int8_float16")
    monkeypatch.setenv("WHISPER_LANGUAGE", "vi")
    monkeypatch.setenv("WHISPER_BEAM_SIZE", "3")
    monkeypatch.setenv("WHISPER_MODEL_CACHE_DIR", str(tmp_path / "models"))
    monkeypatch.setenv("WHISPER_TIMEOUT_SECONDS", "900")
    get_settings.cache_clear()

    try:
        settings = get_settings()
        assert settings.whisper_model_size == "base"
        assert settings.whisper_device == "cuda"
        assert settings.whisper_compute_type == "int8_float16"
        assert settings.whisper_language == "vi"
        assert settings.whisper_beam_size == 3
        assert settings.whisper_model_cache_directory == tmp_path / "models"
        assert settings.whisper_timeout_seconds == 900
    finally:
        get_settings.cache_clear()


def test_empty_whisper_cache_directory_is_unset(monkeypatch) -> None:
    monkeypatch.setenv("WHISPER_MODEL_CACHE_DIR", "")
    get_settings.cache_clear()
    try:
        assert get_settings().whisper_model_cache_directory is None
    finally:
        get_settings.cache_clear()
