import logging
from typing import Callable, List, Tuple
from src.config import Settings
from src.database import PortfolioDatabase
from src.engine import evaluate_portfolio
from src.fetcher import (
    Quote,
    TransientFetchError,
    create_bist_fetcher,
    create_tefas_fetcher,
    fetch_with_retry,
)


logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
)
logger = logging.getLogger("portfolio-service")


def sample_providers() -> List[Tuple[str, str, Callable[[], Quote]]]:
    calls = {"THYAO": 0, "AAL": 0}

    def bist_provider() -> Quote:
        calls["THYAO"] += 1
        if calls["THYAO"] == 1:
            raise TransientFetchError("BIST veri sağlayıcı zaman aşımı (429/timeout)")
        return Quote(
            symbol="THYAO",
            asset_type="BIST",
            price=318.50,
            as_of_date="2026-12-08",
            source="bist_feed_v1",
        )

    def tefas_provider() -> Quote:
        calls["AAL"] += 1
        return Quote(
            symbol="AAL",
            asset_type="TEFAS",
            price=14.82,
            as_of_date="2026-12-08",
            source="tefas_feed_v1",
        )

    return [("THYAO", "BIST", bist_provider), ("AAL", "TEFAS", tefas_provider)]


def build_providers(settings: Settings) -> List[Tuple[str, str, Callable[[], Quote]]]:
    bist_fetcher = (
        create_bist_fetcher(
            url=settings.bist_api_url,
            timeout_sec=settings.request_timeout_sec,
            price_key=settings.bist_price_key,
            date_key=settings.bist_date_key,
        )
        if settings.bist_api_url
        else None
    )

    tefas_fetcher = (
        create_tefas_fetcher(
            url=settings.tefas_api_url,
            timeout_sec=settings.request_timeout_sec,
            price_key=settings.tefas_price_key,
            date_key=settings.tefas_date_key,
        )
        if settings.tefas_api_url
        else None
    )

    if not bist_fetcher and not tefas_fetcher:
        logger.info("BIST_API_URL veya TEFAS_API_URL tanımlı değil; örnek sağlayıcı kullanılıyor.")
        return sample_providers()

    fallback_samples = {sym: fn for sym, _, fn in sample_providers()}
    providers: List[Tuple[str, str, Callable[[], Quote]]] = []

    positions = [
        ("THYAO", "BIST"),
        ("AAL", "TEFAS"),
    ]
    for symbol, asset_type in positions:
        if asset_type == "BIST" and bist_fetcher is not None:
            providers.append((symbol, asset_type, lambda s=symbol, f=bist_fetcher: f.fetch(s)))
        elif asset_type == "TEFAS" and tefas_fetcher is not None:
            providers.append((symbol, asset_type, lambda s=symbol, f=tefas_fetcher: f.fetch(s)))
        elif symbol in fallback_samples:
            providers.append((symbol, asset_type, fallback_samples[symbol]))

    return providers


def run() -> None:
    settings = Settings()
    db = PortfolioDatabase(settings.db_path)

    db.upsert_positions(
        [
            {
                "symbol": "THYAO",
                "asset_type": "BIST",
                "quantity": 100,
                "avg_cost": 285.00,
                "target_price": 315.00,
                "stop_price": 265.00,
            },
            {
                "symbol": "AAL",
                "asset_type": "TEFAS",
                "quantity": 2500,
                "avg_cost": 15.20,
                "target_price": 17.50,
                "stop_price": 14.90,
            },
        ]
    )

    quotes: List[Quote] = []
    for symbol, asset_type, provider in build_providers(settings):
        quote = fetch_with_retry(
            provider,
            max_retries=settings.max_retries,
            base_backoff_sec=settings.base_backoff_sec,
        )
        if quote is not None:
            quotes.append(quote)
        else:
            fallback = db.get_latest_price(symbol)
            if fallback:
                logger.warning(
                    "%s için canlı veri alınamadı; son kayıt (%s) kullanılıyor.",
                    symbol,
                    fallback["as_of_date"],
                )
                quotes.append(
                    Quote(
                        symbol=fallback["symbol"],
                        asset_type=asset_type,
                        price=float(fallback["price"]),
                        as_of_date=fallback["as_of_date"],
                        source=f"fallback:{fallback['source']}",
                    )
                )

    reports = evaluate_portfolio(db, quotes)
    for r in reports:
        print(
            f"[{r.asset_type}] {r.symbol} | Fiyat: {r.current_price:.2f} | "
            f"Değer: {r.market_value:.2f} | K/Z: {r.pnl_amount:+.2f} ({r.pnl_percent:+.2f}%)"
        )
        for alert in r.alerts:
            print(f"  -> ALARM: {alert}")

    db.close()


if __name__ == "__main__":
    run()