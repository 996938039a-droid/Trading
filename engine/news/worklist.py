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
    # your own holdings and waiting buys come first
    mine = [r[0] for r in store.query(
        "select symbol from paper_positions where desk = ? union select symbol from paper_requests "
        "where status = 'waiting' and side = 'buy' order by 1", config["paper"]["my_desk"])]
    shortlist = list(dict.fromkeys([*mine, *shortlist]))
    checks = due(store, config, shortlist, now)
    # the free watcher has read the headlines for everything followed: what it matched gets a deep dive
    leads = {}
    for symbol, url in store.query("select symbol, url from watch_items where published_at >= ? and symbol <> 'MARKET' order by urgent desc, published_at desc",
                                   utc(now - timedelta(days=3))):      # reaches back over a weekend
        leads.setdefault(symbol, []).append(url)
    unread = due(store, config, list(leads), now)      # not one whose news this run has already checked, or it never ends
    leads = {s: urls for s, urls in leads.items() if "news" in unread.get(s, [])}
    flagged_first = sorted(leads, key=lambda s: (s not in mine, list(leads).index(s)))
    deep = flagged_first[:settings["deep_companies_per_run"]]
    checks = {s: ["news", *[k for k in checks.get(s, []) if k != "news"]] for s in deep} | {s: k for s, k in checks.items() if s not in deep}
    # every other recommended, held or waiting stock gets the red-flag search, a few a run, longest unchecked first
    others = [r[0] for r in store.query(
        "select symbol from scan_results where status in ('signal', 'watch') and date >= ? "
        "union select symbol from paper_positions union select symbol from strategy_orders where status = 'waiting' and side = 'buy' "
        "union select symbol from paper_orders where status = 'waiting' order by 1", today - timedelta(days=5)) if r[0] not in checks]
    seen = dict(store.query("select symbol, max(published_at) from checks where kind = 'red_flags' group by symbol"))
    stale = [s for s, kinds in due(store, config, others, now).items() if "red_flags" in kinds]
    stale.sort(key=lambda s: seen[s].timestamp() if s in seen else 0)
    # "load" asks for this list again during a run: what was checked in the last hours counts towards the limit
    done = sum(s in seen and utc(now) - seen[s] < timedelta(hours=12) for s in others)
    checks |= {s: ["red_flags"] for s in stale[:max(0, settings["red_flag_only_per_run"] - done)]}
    return {
        "today": str(today),
        "companies": list(checks),
        "checks_due": checks,
        "deep": deep,
        "leads": {s: leads[s][:8] for s in deep},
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
        "never_fetch": config["search_terms"]["never_fetch"],
    }
