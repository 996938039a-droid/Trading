"""Everything the screens need, as it was known at the decision time (no look-ahead)."""

from datetime import datetime, timedelta

from engine.features import indicators as ind
from engine.features import layers as ly
from engine.ingest.candles import IST
from engine.ingest.store import Store, utc
from engine.regime import regime

HISTORY_DAYS = 1200  # calendar days: enough for a 200-day average plus a year of percentiles


class Market:
    def __init__(self, store: Store, config: dict, as_of: datetime, pool: str = "swing"):
        self.store, self.as_of, self.cutoff = store, as_of, utc(as_of)
        self.rules, self.data = config["rules"], config["data"]
        self.today = as_of.astimezone(IST).date()
        self.benchmark, self.vix = [s.split(":", 1)[1] for s in config["universe"]["indices"]]
        self.pool = [r[0] for r in store.query("select symbol from pools where pool = ? order by rank", pool)]
        self.bars: dict[str, dict] = {}
        self.load(self.pool + [self.benchmark, self.vix])
        self.returns_3m = {s: ind.change(self.bars[s]["close"], 63) for s in self.pool if s in self.bars}
        self._shared, self._news = None, None

    # ---- prices
    def load(self, symbols: list[str]) -> None:
        marks = ",".join("?" * len(symbols))
        for symbol, day, high, low, close, volume in self.store.query(
                f"select symbol, date, high, low, close, volume from candles_day where symbol in ({marks}) "
                "and published_at <= ? and date >= ? order by symbol, date",
                *symbols, self.cutoff, self.today - timedelta(days=HISTORY_DAYS)):
            series = self.bars.setdefault(symbol, {"date": [], "high": [], "low": [], "close": [], "volume": []})
            for key, value in zip(series, (day, high, low, close, volume)):
                series[key].append(value)

    def facts(self, symbol: str) -> dict:
        """The averages and indicators for one stock, on its latest known day."""
        b = self.bars[symbol]
        closes, highs, lows = b["close"], b["high"], b["low"]
        macd, adx = ind.macd(closes), ind.adx(highs, lows, closes)
        others = [v for s, v in self.returns_3m.items() if s != symbol and v is not None]
        own = ind.change(closes, 63)
        return {
            "date": b["date"][-1], "close": closes[-1], "ema_20": ind.ema(closes, 20),
            "sma_50": ind.sma(closes, 50), "sma_200": ind.sma(closes, 200), "rsi": ind.rsi(closes),
            "atr": ind.atr(highs, lows, closes), "macd_histogram": macd and macd["histogram"],
            "adx": adx and adx["adx"], "plus_di": adx and adx["plus_di"], "minus_di": adx and adx["minus_di"],
            "strength_percentile": ly.rank_among(own, others) if own is not None and others else None,
        }

    # ---- world, India, market-wide layers (the same for every stock)
    def rows(self, sql: str, *values) -> list[tuple]:
        return self.store.query(sql, *values, self.cutoff)

    def world_percentiles(self) -> dict:
        rules, out = self.rules["layers"]["global"], {}
        window = self.rules["signals"]["percentile_window_sessions"]
        for name in rules["indices"] + rules["inverted_level"] + rules["inverted_change"]:
            found = self.rows("select date, value from global_series where series = ? and published_at <= ? order by date", name)
            if not found or (self.today - found[-1][0]).days > rules["stale_after_days"]:
                continue
            values = [v for _, v in found]
            if name not in rules["inverted_level"]:
                span = rules["index_return_sessions"] if name in rules["indices"] else rules["change_sessions"]
                values = [100 * (b / a - 1) for a, b in zip(values, values[span:]) if a]
            out[name] = ind.percentile(values[:-1], values[-1] if values else None, window)
        return out

    def macro_changes(self) -> dict:
        rules, out = self.rules["layers"]["india_macro"], {}
        for name in rules["higher_is_better"]:
            found = self.rows("select period, value, published_at from macro_releases where indicator = ? "
                              "and published_at <= ? order by period desc, published_at desc", name)
            latest = found[0] if found else None
            earlier = next((r for r in found if latest and r[0] < latest[0]), None)
            if earlier and (self.cutoff - latest[2]).days <= rules["stale_after_days"]:
                out[name] = latest[1] - earlier[1]
        return out

    def flow_percentiles(self) -> dict:
        rules, signals = self.rules["layers"]["flows"], self.rules["signals"]
        out = {}
        for category, spans in (("FII", {"fii_5d": 5, "fii_20d": 20}), ("DII", {"dii_5d": 5}),
                                ("FII_FUT_LONG_PCT", {"fii_futures_long": 1})):
            found = self.rows("select date, arg_max(net, published_at) from flows where category = ? "
                              "and published_at <= ? group by date order by date", category)
            if not found or (self.today - found[-1][0]).days > rules["stale_after_days"]:
                continue
            values = [v for _, v in found]
            for name, span in spans.items():
                sums = [sum(values[i - span:i]) for i in range(span, len(values) + 1)]
                out[name] = ind.percentile(sums[:-1], sums[-1] if sums else None,
                                           signals["percentile_window_sessions"], signals["web_figure_min_daily_readings"])
        return out

    def breadth(self) -> tuple[ly.Layer, float | None]:
        """Returns the layer and the share of the pool above its 200-day average."""
        rules = self.rules["layers"]["breadth"]
        short, long_, year = rules["short_average"], rules["long_average"], rules["high_low_sessions"]
        marks = ",".join("?" * len(self.pool))
        found = self.store.query(f"""
            with bars as (
                select symbol, date, close,
                    lag(close) over w as previous,
                    avg(close) over (w rows between {short - 1} preceding and current row) as short_average,
                    avg(close) over (w rows between {long_ - 1} preceding and current row) as long_average,
                    max(close) over (w rows between {year} preceding and 1 preceding) as high,
                    min(close) over (w rows between {year} preceding and 1 preceding) as low,
                    count(*) over (w rows between {year} preceding and current row) as seen
                from candles_day where symbol in ({marks}) and published_at <= ? and date >= ?
                window w as (partition by symbol order by date))
            select date,
                100.0 * count(*) filter (where seen >= {short} and close > short_average) / nullif(count(*) filter (where seen >= {short}), 0),
                100.0 * count(*) filter (where seen >= {long_} and close > long_average) / nullif(count(*) filter (where seen >= {long_}), 0),
                count(*) filter (where close > previous), count(*) filter (where close < previous),
                count(*) filter (where seen > {year} and close > high) - count(*) filter (where seen > {year} and close < low),
                count(*) filter (where seen > {year})
            from bars group by date order by date""",
            *self.pool, self.cutoff, self.today - timedelta(days=HISTORY_DAYS)) if self.pool else []
        if not found:
            return ly.missing("price history for the pool"), None
        days, window = rules["advance_decline_days"], self.rules["signals"]["percentile_window_sessions"]
        ratios = []
        for i in range(days, len(found) + 1):
            up, down = sum(r[3] for r in found[i - days:i]), sum(r[4] for r in found[i - days:i])
            ratios.append(up / (up + down) if up + down else 0.5)
        highs_less_lows = [r[5] for r in found if r[6]]
        layer = ly.breadth(found[-1][1], found[-1][2],
                           ind.percentile(ratios[:-1], ratios[-1] if ratios else None, window),
                           ind.percentile(highs_less_lows[:-1], highs_less_lows[-1] if highs_less_lows else None, window))
        return layer, found[-1][2]

    def regime(self, breadth_above_200) -> tuple[str | None, dict]:
        nifty, vix = self.bars.get(self.benchmark), self.bars.get(self.vix)
        facts = dict.fromkeys(["vix_percentile", "nifty_change_5d", "nifty", "sma_50", "sma_200"])
        facts["breadth_above_200"] = breadth_above_200
        if nifty:
            closes = nifty["close"]
            facts |= {"nifty": closes[-1], "nifty_change_5d": ind.change(closes, 5),
                      "sma_50": ind.sma(closes, 50), "sma_200": ind.sma(closes, 200)}
        if vix:
            facts["vix_percentile"] = ind.percentile(
                vix["close"][:-1], vix["close"][-1], self.rules["signals"]["percentile_window_sessions"])
        return regime.classify(facts, self.rules["regime"]), facts

    def sectors(self) -> dict[str, str]:
        return dict(self.rows("select symbol, arg_max(sector, published_at) from sectors where published_at <= ? group by symbol"))

    def shared(self) -> dict:
        if self._shared is None:
            rules = self.rules["layers"]
            breadth, above = self.breadth()
            mood, inputs = self.regime(above)
            world, macro, flows = self.world_percentiles(), self.macro_changes(), self.flow_percentiles()
            self._shared = {
                "regime": mood, "regime_inputs": inputs, "sector_of": self.sectors(),
                "layers": {
                    "global": ly.global_layer(world, rules["global"]) if world else ly.missing("world series"),
                    "india_macro": ly.india_macro(macro, rules["india_macro"]) if macro else ly.missing("economic releases"),
                    "flows": ly.flows(flows, rules["flows"]) if flows else ly.missing("FII and DII flows"),
                    "breadth": breadth,
                },
            }
        return self._shared

    def news(self):
        """The news reader for this moment (engine/news/impact.py)."""
        from engine.news import impact      # here, because the news modules load this file too
        if self._news is None:
            self._news = impact.Reader(self.store, self.cutoff)
        return self._news

    # ---- per stock
    def sector_layer(self, symbol: str) -> ly.Layer:
        rules, sector_of = self.rules["layers"]["sector"], self.shared()["sector_of"]
        if symbol not in sector_of:
            return ly.missing("the company's sector")
        nifty = self.bars.get(self.benchmark)
        base = nifty and tuple(ind.change(nifty["close"], n) for n in (21, 63, 126))
        if not base or None in base:
            return ly.missing("benchmark history")
        members: dict[str, list] = {}
        for other in self.pool:
            if other in sector_of and other in self.bars:
                returns = tuple(ind.change(self.bars[other]["close"], n) for n in (21, 63, 126))
                if None not in returns:
                    members.setdefault(sector_of[other], []).append(returns)
        strength = {name: ly.sector_strength(tuple(sum(x) / len(x) for x in zip(*found)), base, rules)
                    for name, found in members.items()}
        own = sector_of[symbol]
        if own not in strength or len(strength) < rules["min_sectors"]:
            return ly.missing("enough sectors to compare")
        others = [v for name, v in strength.items() if name != own]
        return ly.Layer(ly.rank_among(strength[own], others), {"sector": own, "strength_vs_benchmark": strength[own]})

    def fundamentals_row(self, symbol: str) -> dict | None:
        names = self.store.columns("fundamentals")
        found = self.rows("select * from fundamentals where symbol = ? and published_at <= ? "
                          "order by period_end desc, published_at desc limit 1", symbol)
        if not found:
            return None
        row = dict(zip(names, found[0]))
        limit = self.rules["layers"]["fundamentals"]["stale_after_days"]
        return row if (self.cutoff - row["published_at"]).days <= limit else None

    def fundamentals_layer(self, symbol: str) -> ly.Layer:
        row, sector_of = self.fundamentals_row(symbol), self.shared()["sector_of"]
        if row is None:
            return ly.missing("company figures")
        if symbol not in sector_of:
            return ly.missing("the company's sector")
        rules = self.rules["layers"]["fundamentals"]
        bank = row["gross_npa_pct"] is not None or row["capital_adequacy_pct"] is not None
        weights = rules["bank" if bank else "company"]
        peers = [r for r in (self.fundamentals_row(s) for s, name in sector_of.items()
                             if name == sector_of[symbol] and s != symbol) if r]
        percentiles = {}
        for key in weights:
            values = [p[key] for p in peers if p[key] is not None]
            if row[key] is not None and len(values) >= rules["min_peers"]:
                percentiles[key] = ly.rank_among(row[key], values)
        return ly.fundamentals(percentiles, weights)

    def ownership_layer(self, symbol: str) -> ly.Layer:
        rules = self.rules["layers"]["ownership"]
        found = self.rows("select quarter_end, promoter_pct, institution_pct, pledge_pct, insider_net_qty, published_at "
                          "from shareholding where symbol = ? and published_at <= ? order by quarter_end desc, published_at desc", symbol)
        earlier = next((r for r in found if r[0] < found[0][0]), None) if found else None
        if not earlier or (self.cutoff - found[0][5]).days > rules["stale_after_days"]:
            return ly.missing("shareholding for two quarters")
        return ly.ownership(found[0][3], found[0][1] - earlier[1], found[0][2] - earlier[2], found[0][4], rules)

    def checked(self, symbol: str, kind: str, days: int) -> bool:
        found = self.rows("select max(published_at) from checks where symbol = ? and kind = ? and published_at <= ?", symbol, kind)
        return bool(found[0][0]) and (self.cutoff - found[0][0]).days <= days

    def news_layer(self, symbol: str) -> ly.Layer:
        rules = self.rules["layers"]["news"]
        if not self.checked(symbol, "news", rules["checked_within_days"]):
            return ly.missing("a recent news search")
        sessions = self.bars[self.benchmark]["date"] if self.benchmark in self.bars else []
        items = []
        for tone, importance, published in self.rows(
                "select tone, importance, published_at from news_items where symbol = ? and published_at <= ?", symbol):
            age = sum(day > published.date() for day in sessions)
            if age <= rules["look_back_sessions"]:
                items.append((tone, importance, age))
        return ly.news(items, rules)

    def volume_layer(self, symbol: str) -> ly.Layer:
        rules, b = self.rules["layers"]["volume"], self.bars[symbol]
        layer = ly.volume(ind.relative_volume(b["volume"], rules["window"]), None,
                          ind.up_day_share(b["close"], b["volume"], rules["window"]), rules)
        return layer

    def layers(self, symbol: str, facts: dict) -> dict[str, ly.Layer]:
        chart_facts = {k: facts[k] for k in ("close", "ema_20", "sma_50", "sma_200", "strength_percentile",
                                             "rsi", "macd_histogram", "adx", "plus_di", "minus_di")}
        found = dict(self.shared()["layers"])
        found |= {
            "derivatives": ly.missing("futures open interest"),
            "sector": self.sector_layer(symbol),
            "chart": ly.chart(chart_facts, self.rules["layers"]["chart"]),
            "volume": self.volume_layer(symbol),
            "fundamentals": self.fundamentals_layer(symbol),
            "ownership": self.ownership_layer(symbol),
            "news": self.news_layer(symbol),
        }
        return {name: found[name] for name in self.rules["weights_pct"]}
