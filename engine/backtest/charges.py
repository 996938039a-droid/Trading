"""Checks config/costs.yaml against Kite's charges calculator. Nothing is ordered."""

from .costs import delivery

SAMPLE = {"tradingsymbol": "INFY", "exchange": "NSE", "variety": "regular", "product": "CNC",
          "order_type": "MARKET", "quantity": 100, "average_price": 1000.0}


def compare(client, costs: dict) -> tuple[list[str], bool]:
    rows = []
    for side in ("BUY", "SELL"):  # one at a time: sent together, Kite prices them as a same-day trade
        reply = client.charges([SAMPLE | {"order_id": "1", "transaction_type": side}])
        answer = reply.get("data", reply) if isinstance(reply, dict) else reply
        if not isinstance(answer, list) or len(answer) != 1:
            raise ValueError("unexpected answer from the charges calculator")
        rows += answer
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
