# Architecture and data flow

A Python engine computes everything locally and publishes only results to Supabase, which the web app reads. No component can place a real order.

## System architecture

```mermaid
flowchart TB
  S["Data sources: Kite CLI (read only), NSE files, global, macro, news, fundamentals CSV"] --> E
  subgraph E["Python engine (laptop, later a server)"]
    I[Ingest and health gate]
    A[Analyse and screen]
    P[Plan and simulate]
    F[Fake money broker]
    B[Backtest and report]
    U[Publish and alert]
  end
  E <--> L[("DuckDB + Parquet: full history, minute bars")]
  E --> C[("Supabase: signals, scores, trades, chart data")]
  E --> T[Telegram alerts]
  C <--> W["Web app: phone and laptop"]
```

Data sources · Kite CLI (read only): prices, ticks, holdings. NSE files: daily prices, filings, FII and DII · Global markets, macro releases, news, fundamentals CSV\
Python engine on your laptop (later a small server)\
Ingest and check\
health gate\
Analyse and screen\
layers, regime, desks\
Plan and simulate\
risk, 10,000 paths\
Fake money broker\
fills, ledger, journal\
Backtest and report\
calibration\
Publish and alert\
results only\
Local store: DuckDB and Parquet · full history, minute bars · Supabase (Postgres, login) · signals, scores, trades, chart data\
Web app on phone and laptop · reads results, records journal · Telegram alerts on phone

| From | To | What moves |
| --- | --- | --- |
| Data sources | Ingest | Raw prices, ticks, filings, macro, news |
| Engine | Local store (both ways) | Full history and features |
| Engine | Supabase | Signals, scores, fake trades, chart series |
| Supabase | Web app | Results, after login |
| Web app | Supabase | Journal notes, kill switch, settings |
| Engine | Telegram | Alerts |

Minute data stays local because Supabase’s free plan has a [500 MB database and pauses after a week of inactivity](https://supabase.com/pricing). This replaces the earlier Claude artifact dashboard with a normal web app that Claude Code can build and test.

## Data flow

```mermaid
flowchart TB
  R[1. Raw data with source and time] --> H{2. Health gate}
  H -->|fail| X1[Blocked, reason saved]
  H -->|pass| S[3. Indicators, layer scores, regime]
  S --> D{4. Desk screener and vetoes}
  D -->|fail| X2[Rejected, reason saved]
  D -->|pass| M{5. Simulator and risk limits}
  M -->|fail| X2
  M -->|pass| G[6. Signal shown and alerted; fake fill at a later price]
  G --> J[7. Journal and calibration]
  J -->|tested changes| S
```

1\. Raw data arrives · stored with source and time · 2. Health gate · fresh, complete, sensible · 3. Indicators, layer scores, regime · world, India, sector, stock · 4. Desk screener and vetoes · trade plan and position size · 5. Simulator and risk limits · positive expected value in all variants · 6. Signal shown and alerted · fake broker fills at a later price · 7. Journal and calibration · predicted against actual\
blocked · rejected · rejected · tested · changes

Rejected and blocked items are saved with the reason. Calibration findings change rules only through a new tested config version.

## Schedules (IST)

| Time | Job | Steps |
| --- | --- | --- |
| 06:00 onwards | You sign in: `kite auth login` | Sessions expire daily |
| 08:15 | Morning | Global cues, events, health check, brief |
| 09:30–15:10, trading days | Intraday loop | Ticks to 1-minute bars, signals on closed bars, stops, fills, alerts |
| 18:30 | End of day | Daily data, scores, regime, swing scan, publish |
| Saturday | Weekly | Backup, calibration, performance report |
| 1st of month | Monthly | Long-term scan and review |

## Technology

| Part | Choice |
| --- | --- |
| Engine | Python 3.12, uv, pandas, numpy, pytest, a `tr` command-line tool |
| Local store | DuckDB over Parquet files |
| Cloud | Supabase Postgres and Auth, row-level security |
| Web | React, TypeScript, Vite, installable web app, lightweight-charts |
| Hosting | Vercel or Cloudflare Pages |
| Alerts | Telegram bot |
| News tagging | Claude API, optional, with a monthly spend cap |
| Scheduling | cron or Windows Task Scheduler |

## Folder layout

```
trading-system/
  CLAUDE.md
  .claude/settings.json
  docs/            PRD.md, ARCHITECTURE.md, BUILD_GUIDE.md
  config/          rules.yaml, costs.yaml, universe.yaml
  engine/
    kite/          read-only wrapper
    ingest/  quality/  features/  regime/
    screeners/  planner/  risk/  simulate/
    paper/  backtest/  news/  publish/  alerts/
  web/
  supabase/migrations/
  tests/
  data/            ignored by git
```

## Database tables (Supabase)

| Table | Key columns |
| --- | --- |
| instruments | symbol, exchange, token, sector, indices, surveillance\_flag |
| data\_health | dataset, as\_of, status, message |
| market\_regime | date, regime, inputs |
| stock\_scores | date, symbol, layer scores, total |
| signals | id, desk, symbol, created\_at, data\_as\_of, entry, stop, target, qty, reasons, bear\_case, config\_version, status |
| rejections | date, desk, symbol, failed\_rule |
| simulations | signal\_id, seed, p\_target, p\_stop, p\_time, ev, cvar95, variants |
| paper\_accounts | desk, starting\_cash, cash |
| paper\_orders, paper\_fills | signal\_id, side, qty, price, charges, time |
| paper\_positions | desk, symbol, qty, average\_price, stop, target |
| equity\_curve | desk, date, value, benchmark |
| journal | signal\_id, decision, note, time |
| news\_items | symbol, published\_at, url, summary, tone |
| chart\_series | symbol, interval, bars (recent only) |
| settings | kill\_switch, risk settings |

## Simulator

1. Take the stock’s past returns from periods in the same regime: daily for swing, 5-minute for intraday. Under 250 observations, pool its sector.
2. Build 10,000 paths by block bootstrap (blocks of 5), with a fixed seed.
3. Add shocks with stated probabilities: overnight gap, index fall, crude or rupee move, results miss, thin liquidity.
4. Walk each path: a gap through the stop fills at the gap price. Apply costs.
5. Report probability of target, stop and time exit, expected value, and average loss in the worst 5%.
6. Repeat with three variants (longer history, 1.5x volatility, double slippage). Pass only if expected value stays positive.
7. Run crash replays separately; they show loss, not probability.

The long-term desk uses monthly returns for a range of outcomes, without target or stop probabilities.
