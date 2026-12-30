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
