from pathlib import Path
from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=ROOT / '.env', extra='ignore')
    database_url: str = ''
    bootstrap_database_url: str = ''
    migration_database_url: str = ''
    nlp_database_url: str = ''
    test_database_url: str = ''
    tracefood_migrator_password: str = ''
    tracefood_app_password: str = ''
    tracefood_nlp_password: str = ''
    llm_base_url: str = ''
    llm_model: str = ''
    llm_api_key: str = ''
    assistant_signing_secret: str = ''


settings = Settings()
