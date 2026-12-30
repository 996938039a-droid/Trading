# Product requirements

This product is a personal research and fake money trading system for NSE stocks across intraday, swing and long-term horizons. It suggests and explains; it never places real orders. Numbers below are starting defaults, kept in config files and changed only through testing.

## User, goals and non-goals

The user is one beginner investor in India, using a laptop and a phone.

| Goal | Measure of success |
| --- | --- |
| Explainable suggestions | Every suggestion shows inputs, reasons and cancel condition |
| Honest probabilities | Predicted and actual hit rates differ by under 10 points after 100+ trades per desk |
| Performance | Beats Nifty 50 index fund after costs over at least 6 months of fake money |
| Controlled risk | No breach of position, loss or drawdown limits |
| Learning | Every metric has a plain-language explanation |

**Non-goals:** real order placement, futures or options trading, short selling in version 1, selling or sharing picks, high-frequency trading.

## User stories

- As a user, I see a morning brief: global cues, market regime, events and open positions.
- As a user, I see each desk’s shortlist with entry, stop, target, size and probability.
- As a user, I open a stock and see all layers, charts, bull case and bear case.
- As a user, I see why a stock was rejected.
- As a user, I get a phone alert when an entry, stop or target is hit.
- As a user, I review the fake portfolio against the index and journal my decisions.

## Functional requirements

| ID | Requirement | Accepted when |
| --- | --- | --- |
| F1 | Collect daily and minute prices, indices, global, macro, FII/DII, filings, fundamentals | Each dataset has a last-updated time and source |
| F2 | Data health gate | Stale or broken data blocks new signals and says why |
| F3 | Indicators and layer scores (0–100) | Recomputing the same date gives the same result |
| F4 | Market regime: up, down, sideways, panic | Regime and its inputs are shown |
| F5 | Three desk screeners | Each produces a ranked list, possibly empty |
| F6 | Trade plan and position sizing | Risk limits can’t be exceeded |
| F7 | Scenario simulator, 10,000 paths | Same seed gives same output |
| F8 | Backtester with costs and slippage | Uses only data available on each date |
| F9 | Fake money broker, one account per desk | Ledger reconciles to cash plus holdings |
| F10 | News and filing tagging | Each summary links to its source |
| F11 | Dashboard on phone and laptop | Works at 375 px and 1440 px width |
| F12 | Telegram alerts | Sent once per event, with timestamp |
| F13 | Journal and performance reports | Includes skipped suggestions |

## Default trading rules

**Regime,** checked in this order:

1. Panic: India VIX above its 90th percentile, or Nifty down over 5% in 5 sessions.
2. Up: Nifty above its 200-day average, 50-day above 200-day, and over 55% of Nifty 500 above their 200-day average.
3. Down: Nifty below its 200-day average and breadth under 40%.
4. Sideways: anything else.

In panic, no new trades. In down, swing and intraday risk is halved.

|  | Intraday | Swing | Long term |
| --- | --- | --- | --- |
| Pool | Nifty 100 | Nifty 500, median daily value traded ≥ ₹10 crore | Nifty 500 |
| Entry filter | Gap ≥ 1% or relative volume ≥ 2; 15-minute range breakout above VWAP | Close > 50-day > 200-day average; 3-month relative strength in top 30%; 20-day high on 1.5x volume, or pullback to 20-day EMA | ROCE ≥ 15%, debt/equity ≤ 0.5, 3-year sales and profit growth ≥ 10%, cash flow/profit ≥ 0.7, pledge < 10%, valuation in cheaper 60% of 5 years |
| Stop | Other side of opening range | 2 x ATR(14) | Thesis broken |
| Exit | 1.5 x risk, or 15:10; no entry after 14:30 | 2 x risk, trailing stop, or 20 sessions | Monthly review |
| Risk per trade | 0.25% | 1% | 10% maximum position |
| Max open positions | 3 | 8 | 15 |
| Halt | 2% daily loss or 3 straight losses | 10% drawdown | 20% drawdown review |

Banks and financial firms need separate long-term rules (return on assets, bad loans, capital adequacy). All desks share the 25% sector limit.

Position quantity = floor(account value × risk % ÷ (entry − stop)), capped at 10% of account value.

## Added features

- **Kill switch:** one button pauses all new signals.
- **Event blackout:** no new swing or intraday entry within 2 sessions of results.
- **Why not:** the failed rule for every rejected stock.
- **Replay mode:** run any past day as if it were live.
- **What-if:** change stop, size or shock and see the loss.
- **Calibration board:** predicted against actual hit rates.
- **Audit log:** each signal stores data time, config version and random seed.
- **Glossary:** tap any term for an explanation.

## Screens

Today, Macro and news, Desks, Stock detail, Scenario lab, Portfolio, Journal, Performance, Data health, Settings. The product is visual first: charts and scoring rules are specified in the Analyst rules document.

## Non-functional requirements

- Secrets stay in local environment files; database access requires login.
- Daily run finishes within 30 minutes of starting.
- Core logic has automated tests; risk and ledger code has no untested branch.
- Runs on Windows, macOS or Linux.
- Data is for personal use only.

## Risks and limits

- Free data is incomplete and unofficial sources can break. Fundamentals may need manual CSV import.
- Backtests overstate results if past index members and delisted stocks are missing.
- Intraday fills in fake money are more optimistic than real ones.
- Simulations cannot predict events unlike their inputs.
