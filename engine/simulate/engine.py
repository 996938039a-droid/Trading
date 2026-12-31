"""Runs the simulator for one trade idea: four variants, a market-fall shock and crash replays."""

import zlib
from datetime import date

import numpy as np

from engine.backtest import simulate as desk
from engine.ingest.store import Store
from engine.regime import history as regime_history

from . import paths

FIELDS = ("date", "open", "high", "low", "close")


def exits(config: dict, params: dict | None = None) -> dict:
    swing, params = config["rules"]["desks"]["swing"], params or {}
    return {"stop_atr": params.get("stop_atr_multiple", swing["stop_atr_multiple"]),
            "target_r": params.get("target_r", swing["target_r"]),
            "trail_atr": params.get("trailing_stop_atr_multiple", config["backtest"]["trailing_stop_atr_multiple"]),
            "max_sessions": params.get("max_sessions", swing["max_sessions"])}


class Simulator:
    def __init__(self, store: Store, config: dict, cutoff):
        self.store, self.config, self.cutoff = store, config, cutoff
        self.moods = regime_history.build(store, config, cutoff)
        self.nifty_name = config["universe"]["indices"][0].split(":", 1)[1]
        self.cache: dict = {}

    def bars(self, symbol: str) -> dict:
        if symbol not in self.cache:
            rows = self.store.query(f"select {', '.join(FIELDS)} from candles_day where symbol = ? and published_at <= ? "
                                    "order by date", symbol, self.cutoff)
            self.cache[symbol] = {f: [r[i] for r in rows] for i, f in enumerate(FIELDS)}
        return self.cache[symbol]

    def past(self, symbol: str, mood: str | None) -> np.ndarray:
        steps, days = paths.ratios(self.bars(symbol))
        if mood is None:
            return steps
        return steps[np.array([self.moods.get(d) == mood for d in days], dtype=bool)]

    def history(self, symbol: str, mood: str) -> tuple[np.ndarray, str]:
        need = self.config["simulator"]["min_observations"]
        own = self.past(symbol, mood)
        if len(own) >= need:
            return own, f"{len(own)} of its own {mood} days"
        found = self.store.query("select symbol from sectors where sector = (select arg_max(sector, published_at) "
                                 "from sectors where symbol = ?) group by symbol", symbol)
        peers = [self.past(s, mood) for (s,) in found if len(self.bars(s)["date"]) > 1]
        pooled = np.concatenate(peers) if peers else own
        if len(pooled) >= need:
            return pooled, f"{len(pooled)} {mood} days of its sector"
        every = self.past(symbol, None)
        return every, f"all {len(every)} of its days (too few {mood} days)"

    def market_shock(self) -> tuple[float, float]:
        """(chance on a day, typical size) of a Nifty fall as large as configured."""
        close = np.asarray(self.bars(self.nifty_name)["close"], dtype=float)
        moves = close[1:] / close[:-1] - 1
        falls = moves[moves <= -self.config["simulator"]["market_fall_shock"]["nifty_day_fall_pct"] / 100]
        return (len(falls) / len(moves), float(np.median(falls))) if len(falls) else (0.0, 0.0)

    def run(self, symbol: str, mood: str, close: float, atr: float, qty: int, params: dict | None = None) -> dict:
        sim, rules = self.config["simulator"], exits(self.config, params)
        slip = self.config["backtest"]["slippage_pct"] / 100
        seed = [sim["seed"], zlib.crc32(f"{symbol} {close:.4f}".encode())]
        history, used = self.history(symbol, mood)
        if len(history) < sim["block_days"]:
            return {"passes": False, "used": "not enough history", "variants": {}, "crashes": {}}
        chance, size = self.market_shock()
        variants = {}
        for name, change in sim["variants"].items():
            rng = np.random.default_rng(seed)
            source = self.past(symbol, None) if change.get("history") == "all" else history
            steps = paths.draw(source, sim["paths"], rules["max_sessions"], sim["block_days"], rng)
            steps = 1 + (steps - 1) * change.get("volatility", 1)
            steps = steps * np.where(rng.random(steps.shape[:2]) < chance, 1 + size, 1.0)[..., None]
            result = paths.walk(paths.prices(steps, close), close, atr, slip=slip * change.get("slippage_multiple", 1), **rules)
            variants[name] = paths.summarise(result, qty, self.config["costs"])
        return {"passes": all(v["ev"] > 0 for v in variants.values()), "used": used, "variants": variants,
                "shock": {"chance_per_day": chance, "size": size}, "crashes": self.crashes(symbol, close, atr, qty, rules, slip)}

    def crashes(self, symbol, close, atr, qty, rules, slip) -> dict:
        """What this trade would have lost had it been opened as each past crash began."""
        out = {}
        for name, (start, end) in self.config["simulator"]["crash_replays"].items():
            start, end = date.fromisoformat(start), date.fromisoformat(end)
            for source in (symbol, self.nifty_name):
                steps, days = paths.ratios(self.bars(source))
                chosen = steps[[start <= d <= end for d in days]]
                if len(chosen) >= rules["max_sessions"]:
                    result = paths.walk(paths.prices(chosen[None, : rules["max_sessions"]], close), close, atr, slip=slip, **rules)
                    pnl = paths.money(result, qty, self.config["costs"])
                    out[name] = {"result": float(pnl[0]) if len(pnl) else 0.0, "from": source}
                    break
        return out


def quantity(config: dict, close: float, atr: float, mood: str) -> int:
    swing = config["rules"]["desks"]["swing"]
    risk = swing["risk_per_trade_pct"] / 100
    if mood == "down":
        risk *= config["rules"]["regime"]["effects"]["down"]["risk_multiplier"]
    equity = float(config["rules"]["risk"]["starting_cash_per_desk"])
    found = desk.open_position({"close": close, "atr": atr}, close, equity, risk, equity, config,
                               swing["stop_atr_multiple"], swing["target_r"])
    return found["qty"] if found else 0


def text(found: dict, qty: int) -> list[str]:
    if not found["variants"]:
        return [f"Simulator: {found['used']}"]
    base = found["variants"]["same_mood"]
    lines = [f"Simulator, {qty} shares, from {found['used']}: target {base['p_target']:.0%}, stop {base['p_stop']:.0%}, "
             f"time up {base['p_time']:.0%}; average Rs {base['ev']:+,.0f}, average of the worst 1 in 20 Rs {base['cvar95']:+,.0f}"]
    others = ", ".join(f"{name.replace('_', ' ')} Rs {v['ev']:+,.0f}" for name, v in found["variants"].items())
    lines.append(f"  average in each variant: {others}. {'Passes' if found['passes'] else 'FAILS'} the simulator.")
    if found["crashes"]:
        lines.append("  crash replays: " + ", ".join(
            f"{name} Rs {c['result']:+,.0f}" + ("" if c["from"] != "NIFTY 50" else " (Nifty's days)")
            for name, c in found["crashes"].items()))
    return lines
