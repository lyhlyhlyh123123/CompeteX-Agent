from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    ARK_API_KEY: str = ""
    ARK_ENDPOINT_ID: str = ""
    ARK_BASE_URL: str = "https://ark.cn-beijing.volces.com/api/v3"

    DATABASE_URL: str = "sqlite:///./compete_x.db"

    MAX_ITERATIONS: int = 3
    LLM_TIMEOUT_SECONDS: int = 90
    CORS_ORIGINS: list[str] = [
        "http://localhost:5173",
        "http://localhost:3000",
    ]
    LOG_LEVEL: str = "INFO"

    class Config:
        env_file = ".env"
        env_file_encoding = "utf-8"


settings = Settings()
