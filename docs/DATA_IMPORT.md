# Data you can load by hand

`uv run tr import KIND FILE.csv` loads a whole file or nothing. Every row needs `source` and
`published_at` (the date it became public, as `2026-10-15` or with a time). Leave unknown
figures empty. Column names follow `DATA_DICTIONARY.md`.

| KIND | Must have |
| --- | --- |
| fundamentals | symbol, period_end, source, published_at |
| flows | date, category, net, provisional (yes or no), source, published_at |
| macro | indicator, period, value, source, published_at |
| events | event_id, type, date, source, published_at |
| global | series, date, value, source, published_at |
| sectors | symbol, sector, source, published_at |
| shareholding | symbol, quarter_end, promoter_pct, institution_pct, pledge_pct, source, published_at |
| news | id, symbol, title, url, tone (-2 to 2), importance (1 to 3), source, published_at |
| checks | symbol, kind (red_flags, results_date or news), source, published_at (when it was looked up) |

For `flows`, category is `FII`, `DII` or `FII_FUT_LONG_PCT` (put the long share in `net`).
For `events`, type is `results`, `fraud_or_forensic_audit`, `auditor_resignation`, `debt_default`,
`regulatory_ban` or `surveillance_list`. These CSV files are what the web search automation will fill.
