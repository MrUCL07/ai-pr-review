"""Loads settings from the .env file."""
import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()


@dataclass(frozen=True)
class Settings:
    github_app_id: str = os.getenv("GITHUB_APP_ID", "")
    webhook_secret: str = os.getenv("GITHUB_WEBHOOK_SECRET", "")
    private_key_path: str = os.getenv("GITHUB_PRIVATE_KEY_PATH", "./private-key.pem")
    ollama_url: str = os.getenv("OLLAMA_URL", "http://localhost:11434").rstrip("/")
    model: str = os.getenv("MODEL", "qwen2.5-coder:7b")
    num_ctx: int = int(os.getenv("NUM_CTX", "16384"))
    max_agent_steps: int = int(os.getenv("MAX_AGENT_STEPS", "8"))
    max_patch_chars: int = int(os.getenv("MAX_PATCH_CHARS", "24000"))
    db_path: str = os.getenv("DB_PATH", "reviews.db")

    def private_key(self) -> str:
        return Path(self.private_key_path).read_text()


settings = Settings()
