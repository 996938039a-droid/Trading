"""Zerodha delivery charges from config/costs.yaml."""


def delivery(value: float, side: str, costs: dict) -> dict:
    d, both = costs["delivery"], costs["both"]
    exchange = value * both["exchange_pct"] / 100
    sebi = value * both["sebi_rs_per_crore"] / 1e7
    brokerage = value * d["brokerage_pct"] / 100
    parts = {
        "brokerage": brokerage,
        "stt": value * d["stt_pct"][side] / 100,
        "exchange": exchange,
        "sebi": sebi,
        "stamp": value * d["stamp_pct"][side] / 100,
        "depository": d["depository_rs_per_sell"] if side == "sell" else 0,
        "gst": (brokerage + exchange + sebi) * both["gst_pct"] / 100,
    }
    return parts | {"total": sum(parts.values())}


def intraday(value: float, side: str, costs: dict) -> dict:
    d, both = costs["intraday"], costs["both"]
    exchange = value * both["exchange_pct"] / 100
    sebi = value * both["sebi_rs_per_crore"] / 1e7
    brokerage = min(value * d["brokerage_pct"] / 100, d["brokerage_max_rs"])
    parts = {
        "brokerage": brokerage,
        "stt": value * d["stt_pct"][side] / 100,
        "exchange": exchange,
        "sebi": sebi,
        "stamp": value * d["stamp_pct"][side] / 100,
        "gst": (brokerage + exchange + sebi) * both["gst_pct"] / 100,
    }
    return parts | {"total": sum(parts.values())}
