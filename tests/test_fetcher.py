import io
import json
from urllib import error
import pytest

from src.fetcher import (
    ParseOrClientError,
    TransientFetchError,
    create_bist_fetcher,
    create_tefas_fetcher,
    fetch_with_retry,
)


class _DummyResponse:
    def __init__(self, payload: bytes) -> None:
        self._payload = payload

    def read(self) -> bytes:
        return self._payload

    def __enter__(self) -> "_DummyResponse":
        return self

    def __exit__(self, exc_type, exc_val, exc_tb) -> None:
        return None


def test_http_429_raises_transient_and_recovers_with_retry(monkeypatch):
    fetcher = create_bist_fetcher("https://api.example.test/bist")
    calls = {"count": 0}

    def fake_urlopen(req, timeout=8.0):
        calls["count"] += 1
        if calls["count"] == 1:
            raise error.HTTPError(
                url=req.full_url,
                code=429,
                msg="Too Many Requests",
                hdrs={},
                fp=io.BytesIO(b"rate limit"),
            )
        body = json.dumps({"last_price": "318,50", "date": "2026-12-08T10:00:00Z"}).encode("utf-8")
        return _DummyResponse(body)

    monkeypatch.setattr("src.fetcher.request.urlopen", fake_urlopen)

    quote = fetch_with_retry(
        lambda: fetcher.fetch("THYAO"),
        max_retries=2,
        base_backoff_sec=0.01,
        sleep_fn=lambda _: None,
    )

    assert quote is not None
    assert quote.symbol == "THYAO"
    assert quote.asset_type == "BIST"
    assert quote.price == 318.50
    assert quote.as_of_date == "2026-12-08"
    assert calls["count"] == 2


def test_http_500_raises_transient_error(monkeypatch):
    fetcher = create_tefas_fetcher("https://api.example.test/tefas")

    def fake_urlopen(req, timeout=8.0):
        raise error.HTTPError(
            url=req.full_url,
            code=500,
            msg="Internal Server Error",
            hdrs={},
            fp=io.BytesIO(b"server error"),
        )

    monkeypatch.setattr("src.fetcher.request.urlopen", fake_urlopen)

    with pytest.raises(TransientFetchError):
        fetcher.fetch("AAL")


def test_timeout_raises_transient_error(monkeypatch):
    fetcher = create_bist_fetcher("https://api.example.test/bist", timeout_sec=1.5)

    def fake_urlopen(req, timeout=1.5):
        raise TimeoutError("request timed out")

    monkeypatch.setattr("src.fetcher.request.urlopen", fake_urlopen)

    with pytest.raises(TransientFetchError):
        fetcher.fetch("THYAO")


def test_malformed_json_raises_parse_error_and_does_not_retry(monkeypatch):
    fetcher = create_bist_fetcher("https://api.example.test/bist")
    calls = {"count": 0}

    def fake_urlopen(req, timeout=8.0):
        calls["count"] += 1
        return _DummyResponse(b"{bozuk-json-icerik")

    monkeypatch.setattr("src.fetcher.request.urlopen", fake_urlopen)

    with pytest.raises(ParseOrClientError):
        fetcher.fetch("THYAO")

    result = fetch_with_retry(
        lambda: fetcher.fetch("THYAO"),
        max_retries=3,
        base_backoff_sec=0.01,
        sleep_fn=lambda _: None,
    )

    assert result is None
    assert calls["count"] == 2