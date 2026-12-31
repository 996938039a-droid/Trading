"""What the next web search run should look for."""

from datetime import datetime, timedelta

from engine.ingest.candles import IST
from engine.ingest.store import Store, utc
from engine.news import reports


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
    checks = due(store, config, shortlist, now)
    return {
        "today": str(today),
        "companies": list(checks),
        "checks_due": checks,
        "names": dict(store.query("select symbol, name from companies")),
        "need_company_figures": [s for s in shortlist if s not in have_figures][:settings["company_figures_per_run"]],
        "reports_to_read": [r for r in reports.needed(store, today) if r["status"].startswith("downloaded")],
        "need_shareholding": [s for s in checks if s not in have_holding],
        "flow_days_already_held": flow_days,
        "macro_periods_already_held": macro,
        "news_days": settings["news_days"],
        "never_fetch": config["search_terms"]["never_fetch"],
    }
