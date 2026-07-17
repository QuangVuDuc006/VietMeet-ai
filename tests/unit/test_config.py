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
    get_settings.cache_clear()

    try:
        settings = get_settings()
        assert settings.upload_directory == upload_directory
        assert settings.max_upload_size_bytes == 2048
        assert settings.ffprobe_binary == "custom-ffprobe"
    finally:
        get_settings.cache_clear()
