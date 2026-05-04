from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    database_url: str = "postgresql://memory:memory@db:5432/memory"
    openai_api_key: str = ""
    anthropic_api_key: str = ""
    memory_auth_token: str = ""
    max_body_bytes: int = 1_048_576  # 1 MB

    model_config = {"env_file": ".env", "extra": "ignore"}


settings = Settings()
