from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    # Read from environment variables or the .env file
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str = "sqlite+aiosqlite:///./warsha.db"
    redis_url: str = "redis://localhost:6379/0"
    jwt_secret: str = "dev-secret-change-me"
    access_minutes: int = 15
    refresh_days: int = 7
    cookie_secure: bool = False
    deepseek_api_key: str = ""
    deepseek_model: str = "deepseek-chat"
    ai_base_url: str = "https://api.deepseek.com"
    seed_demo_data: bool = True


settings = Settings()
