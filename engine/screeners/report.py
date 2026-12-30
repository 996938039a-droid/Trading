"""Turns screen results into plain text."""

from collections import Counter

DESK_NAMES = {"swing": "Swing", "long_term": "Long-term"}
LIMIT = 25


def mood(market) -> list[str]:
    shared = market.shared()
    f = shared["regime_inputs"]
    lines = [f"Market mood: {shared['regime'] or 'unknown'}"]
    if None not in f.values():
        lines.append(f"  Nifty {f['nifty']:,.0f} (50-day {f['sma_50']:,.0f}, 200-day {f['sma_200']:,.0f}), "
                     f"5-day change {f['nifty_change_5d']:+.1f}%, VIX percentile {f['vix_percentile']:.0f}, "
                     f"{f['breadth_above_200']:.0f}% of stocks above their 200-day average")
    return lines


def plan(result) -> str:
    p = result.plan
    return f"  buy near {p['entry_about']:,.2f}, stop {p['stop']:,.2f}, target {p['target']:,.2f}" if p else ""


def scan(market, results, desk: str) -> list[str]:
    counts = Counter(r.status for r in results)
    lines = [f"{DESK_NAMES[desk]} screen, {market.as_of:%d %B %Y %H:%M}. {len(results)} stocks."] + mood(market)
    if market.benchmark in market.bars:
        lines.insert(1, f"Prices up to {market.bars[market.benchmark]['date'][-1]}.")
    lines.append("Signals: {}. Passed the filters but no signal: {}. Vetoed: {}. Failed a filter: {}. Blocked by data: {}.".format(
        *(counts[k] for k in ("signal", "watch", "vetoed", "rejected", "blocked"))))
    for status, title in (("signal", "SIGNALS"), ("watch", "PASSED THE FILTERS, NO SIGNAL")):
        chosen = [r for r in results if r.status == status]
        if not chosen:
            continue
        lines.append(f"\n{title}")
        for r in chosen[:LIMIT]:
            lines.append(f"{r.symbol}  score {r.total or 0:.0f}, {r.missing_weight:.0f}% missing{plan(r)}")
            if r.reasons:
                lines.append(f"    no signal because: {'; '.join(r.reasons)}")
            if r.unchecked:
                lines.append(f"    not checked: {', '.join(r.unchecked)}")
        if len(chosen) > LIMIT:
            lines.append(f"... and {len(chosen) - LIMIT} more")
    if not counts["signal"]:
        lines.append("\nNo signals today.")
    lines.append("Why a stock is not listed: tr explain SYMBOL")
    return lines


def explain(market, result) -> list[str]:
    lines = [f"{result.symbol}, {DESK_NAMES[result.desk].lower()} screen: {result.status.upper()}"]
    f = result.facts
    if f:
        numbers = ", ".join(f"{label} {f[key]:,.2f}" for label, key in (
            ("close", "close"), ("20-day EMA", "ema_20"), ("50-day average", "sma_50"),
            ("200-day average", "sma_200"), ("RSI(14)", "rsi"), ("ATR(14)", "atr")) if f[key] is not None)
        lines.append(f"Prices up to {f['date']}: {numbers}")
    lines += [f"  passed: {text}" for text in result.passed]
    lines += [f"  {'failed' if result.status == 'rejected' else 'stops it'}: {text}" for text in result.reasons]
    if result.unchecked:
        lines.append(f"  not checked: {', '.join(result.unchecked)}")
    if result.plan and result.status in ("signal", "watch"):
        lines.append(plan(result))
    if result.layers:
        lines.append(f"Score {result.total or 0:.0f} out of 100, with {result.missing_weight:.0f}% of the weight missing")
        for name, layer in result.layers.items():
            if not layer["weight"]:
                continue
            label = name.replace("_", " ")
            if layer["score"] is None:
                lines.append(f"  {label} (weight {layer['weight']}): MISSING, needs {', '.join(layer['missing'])}")
                continue
            used = ", ".join(f"{k.replace('_', ' ')} {show(v)}" for k, v in layer["inputs"].items())
            note = f" (without: {', '.join(layer['missing']).replace('_', ' ')})" if layer["missing"] else ""
            lines.append(f"  {label} (weight {layer['weight']}): {layer['score']:.0f}{note}\n      from: {used}")
    return lines


def show(value) -> str:
    if isinstance(value, float):
        return f"{value:,.2f}"
    if isinstance(value, list):
        return "[" + ", ".join(str(v).replace("_", " ") for v in value) + "]"
    return str(value)
