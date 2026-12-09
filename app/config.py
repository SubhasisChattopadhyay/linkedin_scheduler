from functools import lru_cache
from pathlib import Path
from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    linkedin_client_id: str = ""
    linkedin_client_secret: str = ""
    linkedin_redirect_uri: str = "http://localhost:8000/auth/linkedin/callback"
    linkedin_version: str = "202609"
    linkedin_scopes: str = "openid profile w_member_social"
    fernet_key: str = ""
    database_path: str = "./data/app.db"
    api_base_url: str = "http://localhost:8000"
    frontend_base_url: str = "http://localhost:8501"
    scheduler_poll_seconds: int = 5
    max_publish_attempts: int = 5
    retry_base_seconds: int = 30
    retry_max_seconds: int = 3600

    @property
    def db_path(self) -> Path:
        return Path(self.database_path)

@lru_cache
def get_settings() -> Settings:
    return Settings()

settings = get_settings()
