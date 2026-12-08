from dataclasses import dataclass
import os
from typing import Optional


def _optional_env(name: str) -> Optional[str]:
    val = os.getenv(name, "").strip()
    return val if val else None


@dataclass(frozen=True)
class Settings:
    db_path: str = os.getenv("DB_PATH", "data/portfolio.db")
    max_retries: int = int(os.getenv("MAX_RETRIES", "3"))
    base_backoff_sec: float = float(os.getenv("BASE_BACKOFF_SEC", "0.5"))
    request_timeout_sec: float = float(os.getenv("REQUEST_TIMEOUT_SEC", "8.0"))

    bist_api_url: Optional[str] = _optional_env("BIST_API_URL")
    bist_price_key: str = os.getenv("BIST_PRICE_KEY", "last_price")
    bist_date_key: str = os.getenv("BIST_DATE_KEY", "date")

    tefas_api_url: Optional[str] = _optional_env("TEFAS_API_URL")
    tefas_price_key: str = os.getenv("TEFAS_PRICE_KEY", "unit_price")
    tefas_date_key: str = os.getenv("TEFAS_DATE_KEY", "price_date")