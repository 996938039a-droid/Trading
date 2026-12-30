"""Checks config/costs.yaml against Kite's charges calculator. Nothing is ordered."""

from .costs import delivery

SAMPLE = {"tradingsymbol": "INFY", "exchange": "NSE", "variety": "regular", "product": "CNC",
          "order_type": "MARKET", "quantity": 100, "average_price": 1000.0}


def compare(client, costs: dict) -> tuple[list[str], bool]:
    orders = [SAMPLE | {"order_id": str(n), "transaction_type": side} for n, side in enumerate(("BUY", "SELL"), 1)]
    reply = client.charges(orders)
    rows = reply.get("data", reply) if isinstance(reply, dict) else reply
    if not isinstance(rows, list) or len(rows) != 2:
        raise ValueError("unexpected answer from the charges calculator")
    lines, same = [], True
    for side, row in zip(("buy", "sell"), rows):
        kite = float(row["charges"]["total"])
        ours = delivery(SAMPLE["quantity"] * SAMPLE["average_price"], side, costs)
        # the calculator leaves out the depository charge, which is billed apart
        expected = ours["total"] - ours["depository"]
        close = abs(kite - expected) <= max(1.0, 0.01 * kite)
        same &= close
        lines.append(f"{side}: ours Rs {expected:.2f}, Kite Rs {kite:.2f}  {'same' if close else 'DIFFERENT'}")
    return lines, same
