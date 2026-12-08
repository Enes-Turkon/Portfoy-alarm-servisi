from src.database import PortfolioDatabase
from src.engine import evaluate_portfolio
from src.fetcher import Quote, TransientFetchError, fetch_with_retry


def test_idempotent_price_and_single_alert_per_day():
    db = PortfolioDatabase(":memory:")
    db.upsert_positions(
        [
            {
                "symbol": "THYAO",
                "asset_type": "BIST",
                "quantity": 10,
                "avg_cost": 200.0,
                "target_price": 220.0,
                "stop_price": 180.0,
            }
        ]
    )

    quote = Quote("THYAO", "BIST", 225.0, "2026-12-08", "test_feed")
    inserted_first = db.save_price_idempotent("THYAO", "BIST", 225.0, "2026-12-08", "test_feed")
    inserted_second = db.save_price_idempotent("THYAO", "BIST", 225.0, "2026-12-08", "test_feed")

    assert inserted_first is True
    assert inserted_second is False

    first_run = evaluate_portfolio(db, [quote])
    second_run = evaluate_portfolio(db, [quote])

    assert len(first_run[0].alerts) == 1
    assert len(second_run[0].alerts) == 0
    db.close()


def test_retry_recovers_after_transient_error():
    attempts = {"count": 0}

    def flaky_op() -> Quote:
        attempts["count"] += 1
        if attempts["count"] < 3:
            raise TransientFetchError("temporary network issue")
        return Quote("AAL", "TEFAS", 15.5, "2026-12-08", "feed")

    result = fetch_with_retry(flaky_op, max_retries=3, base_backoff_sec=0.01, sleep_fn=lambda _: None)
    assert result is not None
    assert result.price == 15.5
    assert attempts["count"] == 3