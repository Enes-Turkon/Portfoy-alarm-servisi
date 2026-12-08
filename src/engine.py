from dataclasses import dataclass
from typing import List
from src.database import PortfolioDatabase
from src.fetcher import Quote


@dataclass(frozen=True)
class PositionReport:
    symbol: str
    asset_type: str
    quantity: float
    avg_cost: float
    current_price: float
    as_of_date: str
    market_value: float
    pnl_amount: float
    pnl_percent: float
    alerts: List[str]


def evaluate_portfolio(db: PortfolioDatabase, quotes: List[Quote]) -> List[PositionReport]:
    for q in quotes:
        db.save_price_idempotent(
            symbol=q.symbol,
            asset_type=q.asset_type,
            price=q.price,
            as_of_date=q.as_of_date,
            source=q.source,
        )

    positions = db.conn.execute("SELECT * FROM positions ORDER BY symbol ASC").fetchall()
    reports: List[PositionReport] = []

    for pos in positions:
        latest = db.get_latest_price(pos["symbol"])
        if latest is None:
            continue

        current_price = float(latest["price"])
        qty = float(pos["quantity"])
        avg_cost = float(pos["avg_cost"])
        cost_total = qty * avg_cost
        market_value = qty * current_price
        pnl_amount = market_value - cost_total
        pnl_percent = ((current_price - avg_cost) / avg_cost) * 100.0

        fired_alerts: List[str] = []
        target = pos["target_price"]
        stop = pos["stop_price"]

        if target is not None and current_price >= float(target):
            msg = f"{pos['symbol']} hedef fiyata ulaştı ({current_price:.2f} >= {float(target):.2f})"
            if db.record_alert_once(pos["symbol"], "TARGET_HIT", latest["as_of_date"], current_price, msg):
                fired_alerts.append(msg)

        if stop is not None and current_price <= float(stop):
            msg = f"{pos['symbol']} zarar-kes seviyesine indi ({current_price:.2f} <= {float(stop):.2f})"
            if db.record_alert_once(pos["symbol"], "STOP_HIT", latest["as_of_date"], current_price, msg):
                fired_alerts.append(msg)

        reports.append(
            PositionReport(
                symbol=pos["symbol"],
                asset_type=pos["asset_type"],
                quantity=qty,
                avg_cost=avg_cost,
                current_price=current_price,
                as_of_date=latest["as_of_date"],
                market_value=market_value,
                pnl_amount=pnl_amount,
                pnl_percent=pnl_percent,
                alerts=fired_alerts,
            )
        )

    return reports