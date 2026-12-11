from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=(".env", "../.env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    database_url: str = "sqlite+aiosqlite:///:memory:"
    secret_key: str = "dev-secret-change-in-production"
    environment: str = "development"
    log_level: str = "INFO"

    # Optional invite code required for instructor self-registration in dev,
    # and mandatory outside development/test.
    instructor_invite_code: str | None = None

    # Explicit CORS origins; when None, development allows local Vite ports and
    # production allows none.
    cors_origins: list[str] | None = None

    # JWT
    jwt_algorithm: str = "HS256"
    jwt_expire_minutes: int = 60 * 8  # 8 hours

    # Session cookies. `secure` was hardcoded False; outside development the
    # cookie must not travel over plain HTTP (ADR 0009).
    cookie_secure: bool | None = None

    # Google OAuth for student login (@ucsd.edu)
    google_client_id: str | None = None
    google_allowed_domain: str = "ucsd.edu"
    enable_student_password_auth: bool | None = None

    @model_validator(mode="after")
    def _reject_default_secret_in_prod(self) -> "Settings":
        if not self.is_development and self.secret_key == "dev-secret-change-in-production":
            raise ValueError("SECRET_KEY must be set to a strong random value outside development")
        return self

    @property
    def is_development(self) -> bool:
        return self.environment in ("development", "test")

    @property
    def effective_cors_origins(self) -> list[str]:
        if self.cors_origins is not None:
            return self.cors_origins
        if self.environment == "development":
            return [
                "http://localhost:5173",
                "http://127.0.0.1:5173",
                "http://localhost:4173",
                "http://127.0.0.1:4173",
            ]
        return []

    @property
    def session_cookie_secure(self) -> bool:
        if self.cookie_secure is not None:
            return self.cookie_secure
        return not self.is_development

    @property
    def student_password_auth_enabled(self) -> bool:
        if self.enable_student_password_auth is not None:
            return self.enable_student_password_auth
        return self.is_development


settings = Settings()
