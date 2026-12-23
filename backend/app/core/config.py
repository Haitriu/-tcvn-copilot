from functools import lru_cache
from pathlib import Path
from typing import Literal, Self

from pydantic import Field, PositiveFloat, PositiveInt, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

DEV_JWT_SECRET = "dev-secret-change-me"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="", env_file=".env", extra="ignore")

    database_url: str = "sqlite:///./data/app.db"
    data_dir: Path = Path("data")
    upload_dir: Path = Path("data/uploads")
    max_upload_mb: PositiveInt = 200
    env: Literal["dev", "prod"] = "dev"
    jwt_secret: str = DEV_JWT_SECRET
    jwt_access_minutes: PositiveInt = 15
    jwt_refresh_days: PositiveInt = 7
    admin_password: SecretStr | None = Field(default=None, exclude=True, repr=False)
    rules_path: Path | None = None
    drawing_dem_path: Path | None = None
    drawing_site_manifest: Path | None = None
    drawing_province_boundaries: Path | None = None
    drawing_province_table: Path | None = None
    drawing_library_dir: Path = Path("data/drawing/anti")
    job_max_attempts: PositiveInt = 3
    job_poll_interval_s: PositiveFloat = 1.0
    llm_provider: str = "fake"
    llm_model_extract: str = "claude-haiku-5-5"
    llm_model_judge: str = "claude-sonnet-5-5"
    embedder: str = "fake"
    personal_ai: bool = False  # dùng gói Claude/ChatGPT đã đăng nhập trên máy này; chỉ cho máy cá nhân
    open_signup: bool = False  # người ngoài tự đăng ký; khi bật, mỗi người chỉ thấy dữ liệu của mình
    google_client_id: str = ""  # có giá trị thì trang đăng nhập hiện nút Google
    ai_user_monthly_usd: PositiveFloat = 0.5  # chỉ áp dụng khi OPEN_SIGNUP=1
    ai_total_monthly_usd: PositiveFloat = 20.0
    user_storage_mb: PositiveInt = 500  # chỉ áp dụng khi OPEN_SIGNUP=1

    @model_validator(mode="after")
    def resolve_defaults(self) -> Self:
        if "upload_dir" not in self.model_fields_set:
            self.upload_dir = self.data_dir / "uploads"
        if self.env == "prod" and (
            self.jwt_secret.strip() in ("", DEV_JWT_SECRET) or len(self.jwt_secret.encode()) < 32
        ):
            raise ValueError("Cần cấu hình JWT_SECRET riêng cho môi trường prod")
        if self.env == "prod" and self.personal_ai:
            raise ValueError("PERSONAL_AI chỉ dùng trên máy cá nhân, không dùng cho máy chủ nhiều người")
        if self.open_signup and self.personal_ai:
            raise ValueError("Không bật đồng thời OPEN_SIGNUP và PERSONAL_AI: gói cá nhân không dùng cho người khác")
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()
