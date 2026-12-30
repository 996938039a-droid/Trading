"""Writes docs/DATA_DICTIONARY.md. Run: python tools/data_dictionary.py"""

from pathlib import Path

LOCAL = {
    "raw_files": ("Every download or import, kept for audit", "file_id:text, dataset:text, path:text, sha256:text, source:text, fetched_at:timestamptz"),
    "candles_day": ("Daily prices", "symbol:text, date:date, open:double, high:double, low:double, close:double, volume:bigint, open_interest:bigint?, adjusted:boolean?, source:text, published_at:timestamptz"),
    "candles_minute": ("One-minute bars, Parquet by month", "symbol:text, ts:timestamptz, open:double, high:double, low:double, close:double, volume:bigint, source:text"),
    "delivery": ("Delivery percentage; empty until a source is approved", "symbol:text, date:date, delivery_qty:bigint, delivery_pct:double, source:text, published_at:timestamptz"),
    "flows": ("FPI and DII net buying, Rs crore", "date:date, category:text, gross_buy:double, gross_sell:double, net:double, provisional:boolean, source:text, published_at:timestamptz"),
    "global_series": ("World indices, rates, currency, oil", "series:text, date:date, value:double, source:text, published_at:timestamptz"),
    "macro_releases": ("Inflation, repo rate, IIP, PMI, GST", "indicator:text, period:date, value:double, previous:double?, source:text, published_at:timestamptz"),
    "fundamentals": ("One row per company and period", "symbol:text, period_end:date, roce_pct:double?, debt_to_equity:double?, sales_growth_3y_pct:double?, profit_growth_3y_pct:double?, cash_flow_to_profit:double?, pledge_pct:double?, pe:double?, pb:double?, pe_percentile_5y:double?, roa_pct:double?, gross_npa_pct:double?, capital_adequacy_pct:double?, loan_growth_pct:double?, source:text, published_at:timestamptz"),
    "shareholding": ("Ownership by quarter", "symbol:text, quarter_end:date, promoter_pct:double, institution_pct:double, pledge_pct:double, insider_net_qty:bigint?, source:text, published_at:timestamptz"),
    "events": ("Results dates, holidays, policy meetings", "event_id:text, symbol:text?, type:text, date:date, source:text, published_at:timestamptz"),
    "index_membership": ("Which stocks were in an index, and when", "index_name:text, symbol:text, from_date:date, to_date:date?, source:text"),
    "features": ("Indicators computed from candles", "symbol:text, date:date, name:text, value:double, config_version:text"),
}

CLOUD = {
    "instruments": ("Stocks and indices", "symbol:text PK, exchange:text PK, token:bigint, name:text, sector:text?, indices:text[], surveillance_flag:text?, updated_at:timestamptz"),
    "data_health": ("Health gate result per dataset", "dataset:text PK, as_of:timestamptz PK, status:text (ok/stale/broken), source:text, message:text?"),
    "market_regime": ("Regime per day", "date:date PK, regime:text (up/down/sideways/panic), inputs:jsonb, config_version:text"),
    "stock_scores": ("Layer scores per stock and day", "date:date PK, symbol:text PK, desk:text PK, layers:jsonb, total:numeric?, missing_weight:numeric, data_as_of:timestamptz, config_version:text"),
    "signals": ("Ideas shown to the owner", "id:uuid PK, desk:text, symbol:text, created_at:timestamptz, data_as_of:timestamptz, entry:numeric, stop:numeric?, target:numeric?, qty:integer, risk_amount:numeric, reasons:jsonb, bear_case:jsonb, cancel_condition:text, unchecked:text[], config_version:text, seed:bigint, status:text (open/filled/cancelled/expired/closed)"),
    "rejections": ("Why a stock was not suggested", "date:date, desk:text, symbol:text, failed_rule:text, detail:jsonb?"),
    "simulations": ("Scenario results per signal", "signal_id:uuid FK, variant:text PK, seed:bigint, paths:integer, p_target:numeric?, p_stop:numeric?, p_time:numeric?, ev:numeric, cvar95:numeric, fan:jsonb"),
    "paper_accounts": ("One fake account per desk", "desk:text PK, starting_cash:numeric, cash:numeric, halted:boolean, halt_reason:text?"),
    "paper_orders": ("Fake orders; never sent anywhere", "id:uuid PK, signal_id:uuid FK, desk:text, side:text, qty:integer, order_type:text, created_at:timestamptz, status:text"),
    "paper_fills": ("Fake fills", "id:uuid PK, order_id:uuid FK, signal_id:uuid FK, side:text, qty:integer, price:numeric, charges:numeric, charges_detail:jsonb, filled_at:timestamptz"),
    "paper_positions": ("Open fake holdings", "desk:text PK, symbol:text PK, qty:integer, average_price:numeric, stop:numeric?, target:numeric?, opened_at:timestamptz"),
    "equity_curve": ("Account value by day", "desk:text PK, date:date PK, value:numeric, benchmark:numeric"),
    "journal": ("The owner's decisions and notes", "id:uuid PK, signal_id:uuid FK?, decision:text (took/skipped/note), note:text, time:timestamptz"),
    "news_items": ("Headlines with tags", "id:uuid PK, symbol:text?, published_at:timestamptz, fetched_at:timestamptz, title:text, url:text, source:text, summary:text?, tone:smallint?, importance:smallint?"),
    "chart_series": ("Recent bars for charts only", "symbol:text PK, interval:text PK, bars:jsonb, updated_at:timestamptz"),
    "settings": ("Kill switch and risk settings, one row", "id:smallint PK, kill_switch:boolean, risk_settings:jsonb, updated_at:timestamptz"),
}

out = ["# Data dictionary", "",
       "Times are stored in UTC and shown in India time. A `?` after a type means the value may be empty.",
       "PK marks the key and FK a link to another table. Money is in rupees.",
       "Every raw record has a `source` and, where it came from outside, a `published_at`.",
       "Columns added beyond ARCHITECTURE.md support the health gate, audit log and \"not checked\" warnings.", ""]
for title, tables in (("Local store (DuckDB and Parquet)", LOCAL), ("Supabase (Postgres, row-level security on every table)", CLOUD)):
    out += [f"## {title}", ""]
    for name, (purpose, cols) in tables.items():
        out += [f"### {name}", "", purpose + ".", "", "| Column | Type |", "| --- | --- |"]
        for col in cols.split(", "):
            column, kind = col.split(":", 1)
            out.append(f"| {column} | {kind} |")
        out.append("")
Path(__file__).resolve().parents[1].joinpath("docs/DATA_DICTIONARY.md").write_text("\n".join(out), encoding="utf-8")
