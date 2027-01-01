"""What the next web search run should look for."""

from datetime import datetime, timedelta

from engine.ingest.candles import IST
from engine.ingest.store import Store, utc


def due(store: Store, config: dict, shortlist: list[str], now: datetime) -> dict:
    """{company: the checks that are missing or about to go out of date}."""
    rules, days = config["rules"], config["collect"]["recheck_after_days"]
    valid = {"red_flags": rules["vetoes"]["checked_within_days"], "results_date": rules["vetoes"]["checked_within_days"],
             "news": rules["layers"]["news"]["checked_within_days"]}
    last = {(s, k): when for s, k, when in store.query(
        "select symbol, kind, max(published_at) from checks where published_at <= ? group by symbol, kind", utc(now))}
    out = {}
    for symbol in shortlist:
        old = [kind for kind in valid if (symbol, kind) not in last
               or utc(now) - last[symbol, kind] >= timedelta(days=min(days[kind], valid[kind]))]
        if old:
            out[symbol] = old
    return out


def build(store: Store, config: dict, now: datetime) -> dict:
    settings, today = config["collect"], now.astimezone(IST).date()
    latest = store.query("select max(date) from scan_results where desk = 'swing'")[0][0]
    shortlist = [r[0] for r in store.query(
        "select symbol from scan_results where desk = 'swing' and date = ? and status in ('signal', 'watch') "
        "order by total desc limit ?", latest, settings["companies_per_run"])] if latest else []
    if not shortlist:
        raise ValueError("no shortlist yet; run: tr scan swing")
    have_figures = {r[0] for r in store.query("select symbol from fundamentals where published_at >= ?",
                                              utc(now - timedelta(days=100)))}
    have_holding = {r[0] for r in store.query("select symbol from shareholding group by symbol "
                                              "having count(distinct quarter_end) >= 2")}
    flow_days = {category: [str(r[0]) for r in store.query(
        "select distinct date from flows where category = ? order by date desc limit 90", category)]
        for category in settings["ranges"]["flows"]}
    macro = {name: [str(r[0]) for r in store.query(
        "select distinct period from macro_releases where indicator = ? order by period desc limit 3", name)]
        for name in settings["ranges"]["macro"]}
    # your own holdings and waiting buys come first and get the full search, like the shortlist
    mine = [r[0] for r in store.query(
        "select symbol from paper_positions where desk = ? union select symbol from paper_requests "
        "where status = 'waiting' and side = 'buy' order by 1", config["paper"]["my_desk"])]
    shortlist = list(dict.fromkeys([*mine, *shortlist]))
    checks = due(store, config, shortlist, now)
    others = [r[0] for r in store.query(
        "select symbol from paper_positions union select symbol from strategy_orders where status = 'waiting' and side = 'buy' "
        "union select symbol from paper_orders where status = 'waiting' "
        "union select symbol from paper_requests where status = 'waiting' and side = 'buy' order by 1") if r[0] not in shortlist]
    checks |= {s: ["red_flags"] for s, kinds in due(store, config, others, now).items() if "red_flags" in kinds}
    return {
        "today": str(today),
        "companies": list(checks),
        "checks_due": checks,
        "deep": [s for s, kinds in checks.items() if "news" in kinds][:settings["deep_companies_per_run"]],
        "names": dict(store.query("select symbol, name from companies")),
        "need_company_figures": [s for s in shortlist if s not in have_figures][:settings["company_figures_per_run"]],
        "need_shareholding": [s for s in checks if s not in have_holding],
        "flow_days_already_held": flow_days,
        "macro_periods_already_held": macro,
        "news_days": settings["news_days"],
        "already_held": {s: urls for s in checks if (urls := [r[0] for r in store.query(
            "select url from news_items where symbol = ? and published_at >= ? order by published_at desc limit 20",
            s, utc(now - timedelta(days=settings["news_days"])))])},
        "your_stocks": mine,
        "sectors": sorted({r[0] for s in mine for r in store.query(
            "select arg_max(sector, published_at) from sectors where symbol = ?", s) if r[0]}),
        "never_fetch": config["search_terms"]["never_fetch"],
    }
