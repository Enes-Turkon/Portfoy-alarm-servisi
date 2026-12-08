from dataclasses import dataclass
from datetime import date
import json
import logging
import random
import socket
import time
from typing import Any, Callable, Dict, Optional
from urllib import error, request


logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class Quote:
    symbol: str
    asset_type: str
    price: float
    as_of_date: str
    source: str


class TransientFetchError(Exception):
    """Zaman aşımı, HTTP 429/5xx veya geçici ağ hatası."""


class ParseOrClientError(Exception):
    """Bozuk yanıt, eksik alan veya yeniden denenmemesi gereken istemci hatası."""


def _parse_positive_float(raw_value: Any, field_name: str, symbol: str) -> float:
    if raw_value is None or isinstance(raw_value, bool):
        raise ParseOrClientError(f"{symbol} için '{field_name}' alanı geçersiz veya boş.")
    try:
        value = float(str(raw_value).replace(",", ".").strip())
    except ValueError as exc:
        raise ParseOrClientError(f"{symbol} için '{field_name}' sayıya çevrilemedi: {raw_value!r}") from exc
    if value <= 0.0:
        raise ParseOrClientError(f"{symbol} için '{field_name}' pozitif olmalı: {value}")
    return value


def _normalize_date(raw_date: Any) -> str:
    if isinstance(raw_date, str) and raw_date.strip():
        return raw_date.strip()[:10]
    return date.today().isoformat()


class JsonEndpointQuoteFetcher:
    """JSON tabanlı BIST veya TEFAS fiyat uç noktasından veri çeken ve doğrulayan istemci."""

    def __init__(
        self,
        url: str,
        asset_type: str,
        source_name: str,
        price_key: str = "price",
        date_key: str = "as_of_date",
        timeout_sec: float = 8.0,
        headers: Optional[Dict[str, str]] = None,
        payload_builder: Optional[Callable[[str], Dict[str, Any]]] = None,
        response_extractor: Optional[Callable[[Dict[str, Any], str], Dict[str, Any]]] = None,
    ) -> None:
        self.url = url
        self.asset_type = asset_type.upper()
        self.source_name = source_name
        self.price_key = price_key
        self.date_key = date_key
        self.timeout_sec = timeout_sec
        self.headers = {
            "Accept": "application/json",
            "User-Agent": "PortfoyAlarmServisi/1.0",
            **(headers or {}),
        }
        self.payload_builder = payload_builder
        self.response_extractor = response_extractor

    def _build_request(self, symbol: str) -> request.Request:
        clean_symbol = symbol.strip().upper()
        if self.payload_builder is not None:
            body = json.dumps(self.payload_builder(clean_symbol)).encode("utf-8")
            req_headers = {**self.headers, "Content-Type": "application/json"}
            return request.Request(self.url, data=body, headers=req_headers, method="POST")

        separator = "&" if "?" in self.url else "?"
        target_url = f"{self.url}{separator}symbol={clean_symbol}"
        return request.Request(target_url, headers=self.headers, method="GET")

    def fetch(self, symbol: str) -> Quote:
        clean_symbol = symbol.strip().upper()
        req = self._build_request(clean_symbol)

        try:
            with request.urlopen(req, timeout=self.timeout_sec) as resp:
                raw_bytes = resp.read()
        except error.HTTPError as exc:
            if exc.code == 429 or 500 <= exc.code < 600:
                raise TransientFetchError(
                    f"{clean_symbol} ({self.source_name}) HTTP {exc.code} hatası döndürdü."
                ) from exc
            raise ParseOrClientError(
                f"{clean_symbol} ({self.source_name}) kalıcı HTTP {exc.code} hatası döndürdü."
            ) from exc
        except (error.URLError, TimeoutError, socket.timeout, OSError) as exc:
            raise TransientFetchError(
                f"{clean_symbol} ({self.source_name}) ağ/zaman aşımı hatası: {exc}"
            ) from exc

        try:
            decoded = raw_bytes.decode("utf-8")
            payload = json.loads(decoded)
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ParseOrClientError(
                f"{clean_symbol} ({self.source_name}) geçersiz JSON yanıtı döndürdü."
            ) from exc

        if not isinstance(payload, dict):
            raise ParseOrClientError(
                f"{clean_symbol} ({self.source_name}) kök JSON nesnesi sözlük değil."
            )

        record = self.response_extractor(payload, clean_symbol) if self.response_extractor else payload
        if not isinstance(record, dict):
            raise ParseOrClientError(
                f"{clean_symbol} ({self.source_name}) kayıt alanı sözlük değil."
            )

        price = _parse_positive_float(record.get(self.price_key), self.price_key, clean_symbol)
        as_of_date = _normalize_date(record.get(self.date_key))

        return Quote(
            symbol=clean_symbol,
            asset_type=self.asset_type,
            price=price,
            as_of_date=as_of_date,
            source=self.source_name,
        )


def create_bist_fetcher(
    url: str,
    timeout_sec: float = 8.0,
    price_key: str = "last_price",
    date_key: str = "date",
) -> JsonEndpointQuoteFetcher:
    return JsonEndpointQuoteFetcher(
        url=url,
        asset_type="BIST",
        source_name="bist_json_api",
        price_key=price_key,
        date_key=date_key,
        timeout_sec=timeout_sec,
    )


def create_tefas_fetcher(
    url: str,
    timeout_sec: float = 8.0,
    price_key: str = "unit_price",
    date_key: str = "price_date",
) -> JsonEndpointQuoteFetcher:
    return JsonEndpointQuoteFetcher(
        url=url,
        asset_type="TEFAS",
        source_name="tefas_json_api",
        price_key=price_key,
        date_key=date_key,
        timeout_sec=timeout_sec,
    )


def fetch_with_retry(
    operation: Callable[[], Quote],
    max_retries: int = 3,
    base_backoff_sec: float = 0.5,
    sleep_fn: Callable[[float], None] = time.sleep,
) -> Optional[Quote]:
    for attempt in range(max_retries + 1):
        try:
            return operation()
        except TransientFetchError as exc:
            if attempt == max_retries:
                logger.error("Veri çekme başarısız (%s deneme tükendi): %s", attempt + 1, exc)
                return None
            backoff = base_backoff_sec * (2 ** attempt) + random.uniform(0.0, 0.1)
            logger.warning(
                "Geçici hata (deneme %s/%s): %s -> %.2fs sonra tekrar denenecek",
                attempt + 1,
                max_retries,
                exc,
                backoff,
            )
            sleep_fn(backoff)
        except ParseOrClientError as exc:
            logger.error("Ayrıştırma veya istemci hatası (yeniden denenmeyecek): %s", exc)
            return None
    return None