from pathlib import Path

import pytest
from app.core.config import DEV_JWT_SECRET, Settings, get_settings
from pydantic import ValidationError

_CONFIG_ENV_VARS = (
    "DATABASE_URL",
    "DATA_DIR",
    "UPLOAD_DIR",
    "MAX_UPLOAD_MB",
    "ENV",
    "JWT_SECRET",
    "JOB_MAX_ATTEMPTS",
    "JOB_POLL_INTERVAL_S",
    "LLM_PROVIDER",
    "LLM_MODEL_EXTRACT",
    "LLM_MODEL_JUDGE",
    "EMBEDDER",
    "PERSONAL_AI",
    "OPEN_SIGNUP",
)


def _clear_config_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for var in _CONFIG_ENV_VARS:
        monkeypatch.delenv(var, raising=False)


def test_settings_defaults(monkeypatch: pytest.MonkeyPatch) -> None:
    _clear_config_env(monkeypatch)
    get_settings.cache_clear()
    try:
        settings = get_settings()
        assert settings.database_url == "sqlite:///./data/app.db"
        assert settings.data_dir == Path("data")
        assert settings.upload_dir == Path("data/uploads")
        assert settings.max_upload_mb == 200
        assert settings.env == "dev"
        assert settings.jwt_secret == DEV_JWT_SECRET
        assert settings.job_max_attempts == 3
        assert settings.job_poll_interval_s == 1.0
        assert settings.llm_provider == "fake"
        assert settings.llm_model_extract == "claude-haiku-5-5"
        assert settings.llm_model_judge == "claude-sonnet-5-5"
        assert settings.embedder == "fake"
    finally:
        get_settings.cache_clear()


def test_settings_reads_from_env_and_resolves_upload_dir(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _clear_config_env(monkeypatch)
    data_dir = tmp_path / "custom_data"
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{tmp_path / 'custom.db'}")
    monkeypatch.setenv("DATA_DIR", str(data_dir))
    monkeypatch.setenv("MAX_UPLOAD_MB", "50")
    monkeypatch.setenv("JOB_MAX_ATTEMPTS", "5")
    monkeypatch.setenv("JOB_POLL_INTERVAL_S", "0.25")
    monkeypatch.setenv("LLM_PROVIDER", "claude")
    monkeypatch.setenv("EMBEDDER", "bge-m3")
    get_settings.cache_clear()
    try:
        settings = get_settings()
        assert settings.database_url == f"sqlite:///{tmp_path / 'custom.db'}"
        assert settings.data_dir == data_dir
        assert settings.upload_dir == data_dir / "uploads"
        assert settings.max_upload_mb == 50
        assert settings.job_max_attempts == 5
        assert settings.job_poll_interval_s == 0.25
        assert settings.llm_provider == "claude"
        assert settings.embedder == "bge-m3"
        assert get_settings() is settings

        explicit_uploads = tmp_path / "explicit_uploads"
        monkeypatch.setenv("UPLOAD_DIR", str(explicit_uploads))
        get_settings.cache_clear()
        updated = get_settings()
        assert updated.upload_dir == explicit_uploads
    finally:
        get_settings.cache_clear()


@pytest.mark.parametrize("bad_secret", [DEV_JWT_SECRET, "", "   ", f" {DEV_JWT_SECRET} "])
def test_prod_rejects_default_or_blank_jwt_secret(
    bad_secret: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    _clear_config_env(monkeypatch)
    monkeypatch.setenv("ENV", "prod")
    monkeypatch.setenv("JWT_SECRET", bad_secret)
    get_settings.cache_clear()
    try:
        with pytest.raises(ValidationError, match="JWT_SECRET"):
            get_settings()
    finally:
        get_settings.cache_clear()


def test_prod_accepts_custom_jwt_secret(monkeypatch: pytest.MonkeyPatch) -> None:
    _clear_config_env(monkeypatch)
    monkeypatch.setenv("ENV", "prod")
    monkeypatch.setenv("JWT_SECRET", "prod-strong-secret-key-with-32-plus-bytes")
    get_settings.cache_clear()
    try:
        settings = Settings()
        assert settings.env == "prod"
        assert settings.jwt_secret == "prod-strong-secret-key-with-32-plus-bytes"
    finally:
        get_settings.cache_clear()
