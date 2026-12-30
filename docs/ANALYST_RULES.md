# Analyst rules, data sources and visuals

These are the exact starting rules, so the build does not invent its own. They are proposed defaults, not yet tested, and live in config files.

## Scoring basics

- Every layer scores 0–100; 50 is neutral.
- P(x) means the percentile of x in its last 252 sessions, times 100. “Inverted” means 100 − P(x).
- A missing layer is dropped and the other weights rescaled. If over 20% of weight is missing, no signal is made.
- A signal needs a total of 65 or more, the desk’s PRD filters and no veto.

## Layer formulas

| Layer | Formula |
| --- | --- |
| Global | Mean of: P(S&P 500, Nasdaq, Nikkei and Hang Seng 5-day returns), inverted US VIX, and inverted 20-day changes in US 10-year yield, dollar index, USD/INR and Brent |
| India macro | Mean over inflation, repo rate, IIP, PMI and GST growth: improving 70, unchanged 50, worsening 30; then sector adjustment |
| Flows | 0.4 P(FII net 5-day) + 0.2 P(FII net 20-day) + 0.2 P(DII net 5-day) + 0.2 P(FII index futures long share) |
| Breadth | Mean of: % of stocks above 50-day average, % above 200-day, P(10-day advance/decline), P(new highs minus new lows) |
| Derivatives | Price and open interest: long build-up 80, short covering 65, long unwinding 35, short build-up 20. Dropped for stocks without futures |
| Sector | Percentile among sectors of strength against Nifty: 0.3 x 1-month + 0.4 x 3-month + 0.3 x 6-month |
| Chart | Points: above 20 EMA 10, above 50-day 15, above 200-day 15, 50-day above 200-day 10, 3-month strength percentile x 0.2, RSI 50–70 10, MACD histogram above 0 10, ADX above 25 with +DI above −DI 10 |
| Volume | 40 x min(relative volume / 2, 1) + 0.3 x P(delivery %) + 30 x share of 20-day volume on up days. Intraday: time-of-day relative volume and position against VWAP |
| Fundamentals | Points by sector percentile: ROCE 20, sales growth 15, profit growth 15, low debt 15, cash flow/profit 15, cheap valuation 20 |
| Fundamentals (banks) | Return on assets 25, low bad loans 25, capital adequacy 15, loan growth 15, low price/book 20 |
| Ownership | Start 50. Pledge above 0: −15. Promoter holding up or down: ±10. Institutions up or down: ±10. Insider buying: +10 |
| News | 50 + 10 x sum(tone −2 to +2, times importance 1 to 3, halving every 2 sessions), limited to 0–100 |

**Sector adjustment (±10):** dearer crude hurts aviation, paints and fuel retailers and helps producers. A weaker rupee helps IT and pharma exporters. Rate cuts help banks, autos and realty. Claude Code must test these links before relying on them.

## Weights by desk (%)

| Layer | Intraday | Swing | Long term |
| --- | --- | --- | --- |
| Global | 10 | 8 | 3 |
| India macro | 0 | 5 | 10 |
| Flows | 5 | 10 | 2 |
| Breadth | 10 | 7 | 0 |
| Derivatives | 5 | 5 | 0 |
| Sector | 15 | 15 | 10 |
| Chart | 20 | 20 | 5 |
| Volume | 25 | 15 | 0 |
| Fundamentals | 0 | 5 | 50 |
| Ownership | 0 | 3 | 15 |
| News | 10 | 7 | 5 |

## Vetoes

Reject on any of: fraud or forensic audit, auditor resignation, debt default, regulatory ban, NSE surveillance list, results within 2 sessions (intraday and swing), or too little liquidity.

## Chart patterns

A pivot is a high or low not beaten by 5 bars on either side. It counts only once those 5 later bars exist.

| Pattern | Detection rule |
| --- | --- |
| Support and resistance | 2 or more pivots within 0.5 ATR |
| Breakout | Close beyond the level by 0.25 ATR on 1.5x volume |
| Double bottom or top | Two pivots within 3%, 10–60 bars apart, 5% swing between; confirmed past the middle point |
| Head and shoulders | Middle pivot 3% beyond two shoulders within 3% of each other; close through neckline |
| Cup and handle | 12–35% deep, 30–130 bars, handle 5–20 bars retracing under a third |
| Flag | 10% move within 10 bars, then 5–15 bars retracing under 38% |
| Candles | Engulfing, hammer, shooting star, morning and evening star, only at support or resistance |

Bearish patterns are warnings. A pattern adds to the score only after 100 or more past cases show a positive result after costs.

## Data sources

Each must be tested by Claude Code before use.

| Data | Primary source | Fallback |
| --- | --- | --- |
| Prices, ticks, holdings | Kite CLI | NSE daily files |
| Delivery, bulk deals, participant open interest | NSE reports | Manual CSV |
| FII and DII cash flows | [NSE daily figures](https://dalalos.in/guides/fii-dii-data-download) | Manual CSV; NSDL for FPI |
| Global markets | yfinance (unofficial) | FRED for US series |
| Inflation, IIP, GDP | [MoSPI eSankhyiki](https://esankhyiki.mospi.gov.in) | Manual entry |
| Rates, reserves, rupee | [RBI data portal](https://data.rbi.org.in) | Manual entry |
| PMI, GST, monsoon | Official releases | Manual entry |
| Company filings | [NSE RSS feeds](https://www.nseindia.com/static/rss-feed) | BSE announcements |
| Regulation | [SEBI RSS](https://www.sebi.gov.in/sebirss.xml) | SEBI website |
| Market news | [Pulse by Zerodha feed](https://pulse.zerodha.com/feed.xml) | Publisher RSS feeds |
| Fundamentals, shareholding | NSE filings | CSV import |
| GIFT Nifty | No free source confirmed: research | Leave out and say so |

## Visual design

Every screen leads with a picture and one plain sentence saying what it means. Design for the phone first, with dark mode and labels as well as colour.

| Screen | Visuals |
| --- | --- |
| Today | Market mood dial, global heat map, FII/DII bars, sector rotation quadrant, desk cards |
| Macro and news | Indicator sparklines, event calendar, news timeline with tone and importance |
| Stock | Candles with patterns, levels, entry, stop, target, volume, VWAP; layer radar; score waterfall; news pins |
| Scenario lab | Fan of simulated paths, outcome histogram, probability gauge, shock sliders, crash replay bars |
| Portfolio | Value against Nifty, drawdown, allocation donut, correlation heat map |
| Performance | Calibration plot, profit and loss distribution, results by desk and pattern |
| Data health | Traffic light for each source |
