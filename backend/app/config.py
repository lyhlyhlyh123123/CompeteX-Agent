from pathlib import Path

from pydantic_settings import BaseSettings


ROOT_DIR = Path(__file__).resolve().parents[2]
ROOT_ENV_FILE = ROOT_DIR / ".env"


class Settings(BaseSettings):
    ARK_API_KEY: str = ""
    ARK_ENDPOINT_ID: str = ""
    ARK_BASE_URL: str = "https://ark.cn-beijing.volces.com/api/v3"

    DATABASE_URL: str = "postgresql+psycopg://competex:competex@127.0.0.1:5432/competex_agent"
    EVIDENCE_CHUNK_SIZE: int = 900
    EVIDENCE_CHUNK_OVERLAP: int = 120

    TAVILY_API_KEY: str = ""

    MAX_ITERATIONS: int = 3
    LLM_TIMEOUT_SECONDS: int = 90
    CORS_ORIGINS: list[str] = [
        "http://localhost:5173",
        "http://localhost:3000",
    ]
    LOG_LEVEL: str = "INFO"

    class Config:
        env_file = str(ROOT_ENV_FILE)
        env_file_encoding = "utf-8"


settings = Settings()
