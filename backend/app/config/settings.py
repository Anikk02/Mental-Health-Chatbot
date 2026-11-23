"""Typed environment configuration. Missing optional secrets never break imports."""
from pathlib import Path
import os
from typing import Optional

from pydantic import BaseSettings


class Settings(BaseSettings):
    """Validated settings loaded from environment variables and backend .env."""

    hf_token: Optional[str] = None
    model_repo: str = "anikk/trained-mentalchat-model"
    hf_home: str = "/tmp/huggingface"
    classifier_model: str = "distilbert-base-uncased-finetuned-sst-2-english"
    frontend_url: Optional[str] = None
    frontend_base: Optional[str] = None
    mongo_uri: str = "mongodb://localhost:27017"
    mongo_db: str = "mentalchat"
    jwt_secret_key: str = ""
    data_encryption_key: Optional[str] = None
    jwt_algorithm: str = "HS256"
    access_token_expire_minutes: int = 60
    refresh_token_expire_days: int = 30
    smtp_host: Optional[str] = None
    smtp_port: int = 587
    smtp_user: Optional[str] = None
    smtp_pass: Optional[str] = None
    from_email: Optional[str] = None
    use_cuda: str = "auto"

    class Config:
        """Pydantic environment loading options for local and hosted deployments."""

        env_file = (
            None
            if os.getenv("RAILWAY_ENVIRONMENT")
            else str(Path(__file__).resolve().parents[2] / ".env")
        )
        env_file_encoding = "utf-8"
        case_sensitive = False

    def __init__(self, **values):
        """Apply local defaults for frontend URLs and sender email configuration."""
        super().__init__(**values)
        if not self.frontend_base:
            self.frontend_base = self.frontend_url or "http://localhost:3000"
        if not self.from_email:
            self.from_email = self.smtp_user


settings = Settings()
