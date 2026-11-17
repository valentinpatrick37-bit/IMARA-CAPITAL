from pydantic_settings import BaseSettings, SettingsConfigDict

class Settings(BaseSettings):
    supabase_url: str
    supabase_service_role_key: str
    tradesync_hmac_secret: str
    fred_api_key: str = ""
    fonda_timezone: str = "Europe/Lisbon"
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

settings = Settings()
