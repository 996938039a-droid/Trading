# Decisions

Each entry is a proposal until the owner approves it.

On 30 December the owner asked Claude to decide the open items by this rule: free first, otherwise web search or automation. Entries marked "chosen by Claude" were decided that way, and the owner can change any of them.

| ID | Question | Proposal | Status |
| --- | --- | --- | --- |
| D1 | NSE's terms forbid automated collection and simulation use | Take nothing from NSE's website unless NSE agrees in writing | Chosen by Claude under the owner's delegation, 30 December |
| D2 | May Kite price history be kept on the owner's computer for private research and fake trading? | Keep history locally; asking Zerodha is optional | Owner decided on 30 December to go ahead; not confirmed by Zerodha |
| D3 | Web app or Claude artifact? | Artifact first, with results kept in Supabase so a web app stays possible | Chosen by Claude under the owner's delegation, 30 December |
| D4 | Where do company fundamentals come from? | Claude finds company reports by web search; start the long-term desk last | Owner asked for automation on 30 December |
| D5 | How much fake money per desk? | Rs 5 lakh each | Approved by owner on 30 December |
| D6 | The 10% position cap overrides the risk rule | Keep the cap | Chosen by Claude under the owner's delegation, 30 December |
| D7 | Gaps in the written rules | The small definitions below | Chosen by Claude under the owner's delegation, 30 December |
| D8 | Paid services | Use none; news tagging runs in scheduled Claude tasks | Owner asked for free on 30 December |
| D9 | Manual inputs, X and Reddit | Automate as in AUTOMATION.md; leave out X and Reddit | Chosen by Claude under the owner's delegation, 30 December |
| D10 | Stock pool without Nifty member lists | The 500 (swing, long term) and 100 (intraday) most traded NSE stocks, by 6-month median value from Kite | Approved by owner on 30 December |
| D11 | FII futures positions and delivery percentage without NSE files | Read from news and stock sites; show when two agree; score after 60 readings | Chosen by Claude under the owner's delegation, 30 December |

## D1. NSE website data

**Effect.** No NSE files. Bulk deals are left out. FII futures positions and delivery % follow D11. The flows layer uses NSDL figures for cash flows. Missing parts are dropped and the rest of the layer rescaled, as ANALYST_RULES.md already does for whole layers.

**Gap that remains.** The surveillance-list veto has no approved source. Until one exists, every signal says "surveillance list not checked", and the owner checks the stock on NSE's site before acting on anything. NSE filings have the same problem, so the auditor, fraud and default vetoes rely on news and BSE filings if BSE's terms allow it. The "results within 2 sessions" block has the same gap: until a permitted results calendar is confirmed, the owner types in results dates for stocks that pass, and an idea without one says "results date not checked".

## D2. Kite price history

**Owner's decision, 30 December 2026:** saving historical price data is allowed, so the build does not wait for Zerodha. This is the owner's judgement. The published terms and forum replies still conflict (see RESEARCH.md) and Zerodha has not confirmed it.

History stays on the owner's computer. The repository is public, so real market data, holdings, account details and keys never go into git.

Optional message to Zerodha, to settle it, from the email address on the account:

> I use Kite CLI with my own Zerodha account, only for myself. May I (1) keep daily and minute price history on my own computer for private research and backtesting, (2) use it for private fake money trading that nobody else sees, and (3) keep calculated results, such as scores and charts, in a private online database only I can open? I will not share or sell any data. If any of this is not allowed, what is?

## D3. Artifact or web app

**What works in an artifact.** Charts, phone and laptop layouts, dark mode, a private link behind the Claude login, and saved notes. There is nothing to host and no login to build.

**What does not.** The page cannot collect data, run scans or run on a schedule. The Python engine still does that. A page also cannot contact outside websites, so data must arrive in one of two ways:

| Route | How | Verdict |
| --- | --- | --- |
| Supabase connector | The engine writes to Supabase and the page reads it through a connector | Recommended, with a narrow connector |
| Page's own storage (100 MB) | Claude writes results into it | Good for a demo and for journal notes. No documented way for the Python engine to write to it |

**Access risk.** The normal Supabase connector would let the page's `execute_sql` calls reach every Supabase project in the account. Supabase supports a [connection limited to one project and to reading only](https://supabase.com/docs/guides/ai-tools/mcp), so the trading page should use a separate connection set up that way.

**Trade-offs against a web app.** The page is not installable on its own, needs a Claude login, and refreshes on a timer and not instantly. The kill switch is the weak point: a read-only page cannot set it, so it should be a Telegram command (`/pause`) that the engine reads directly.

**Tested.** A page with made-up data, reading and saving through its own storage. **Not tested.** Reading Supabase from a page, because there is no trading database yet.

## D4. Fundamentals

No free ready-made feed was found. Claude searches for each shortlisted company's own annual report and results, and the program calculates ROCE, debt, growth, cash flow and valuation. See AUTOMATION.md for the checks. Swing gives fundamentals 5% and ownership 3%, so it can start without them.

## D5. Starting fake money

The PRD gives risk as a percentage but no starting amount. At Rs 5 lakh, the 10% cap allows Rs 50,000 a stock, so most Nifty 500 shares can be bought in sensible quantities. A figure close to what the owner might really invest makes the practice more useful.

## D6. Position cap

Risk is 1% of the account per swing trade, but no position may exceed 10% of it. With a stop closer than 10% from entry, the cap always wins. In the worked example the real risk is 0.43%, not 1%. For intraday the cap wins whenever the stop is closer than 2.5%. The cap is the safer limit, so keep it and always show the actual risk.

## D7. Definitions the documents leave open

- **Percentile:** compared with the previous 252 sessions, today excluded, ties counted as half.
- **Global layer:** nine equal parts.
- **Macro "improving":** lower inflation, lower repo rate, higher IIP, PMI and GST growth than the previous release.
- **Averages:** EMA starts from a simple average; RSI, ATR and ADX use Wilder's method. Our SMA, EMA, RSI and ATR examples match the TA-Lib library exactly. MACD and ADX differ by under 0.1 because the libraries start the first value differently.
- **Fill price:** the first traded price after the signal: next session's open for swing and long term, next one-minute bar's open for intraday.
- **Same bar touches stop and target:** count it as the stop.
- **Closing auction:** the daily close is the official close, and signals run at 18:30, after it is known. The auction itself is not simulated.
- **Survivorship:** past Nifty 500 members were not found free, so every backtest report says its results are probably too good.

## D8. Free only

Nothing paid is used. News tagging (Step 9) runs inside scheduled Claude tasks on the owner's plan instead of the paid API, so the News layer stays.

## D9. Automation, X and Reddit

Every manual input is replaced as far as possible; the daily Kite sign-in is not. X costs money and bans scraping, and Reddit is closing public access, so neither is used. Details in AUTOMATION.md.

## D10. Stock pool

Nifty Indices and NSE ban automated collection, and typing lists by hand is what the owner wants to avoid. A pool worked out from traded value needs no list. It differs from Nifty 500, so results are not directly comparable with that index's members. Nifty 50 remains the benchmark.

## D11. FII futures positions and delivery percentage

The owner asked whether these can be found by web search. FII index futures long and short figures are published daily by news sites. Delivery percentage is patchier: available on stock sites, but not reliably for every stock or with a date. See AUTOMATION.md for the rule.

## D13. Phase 2 definitions (chosen by Claude under the owner's delegation)

- The stock list is built with `market search` on Kite for each letter and digit. Fund units, value indicators and series codes are left out by the patterns in `config/universe.yaml`.
- Prices are kept in one DuckDB file under `data/`, not Parquet files.
- World series come from Yahoo through `yfinance` (unofficial, personal use only) and count as known at 07:00 India time the next day.
- Company filings, NSE daily files and FII and DII figures have no permitted free feed yet. They load from CSV with `tr import`.

## D14. Final closing prices and impossible rows (chosen by Claude under the owner's delegation)

- Kite's daily close is provisional in the evening (seen on 30 December: last trade at 23:12, official close by 00:22). A day is stored only from 00:30 the next day. This replaces the 18:30 signal run in D7: swing and long-term signals run the next morning before the market opens. Fills stay at that morning's open.
- Impossible price rows (zero prices, high or low that cannot be) are moved to `rejected_bars`, not deleted. A stock is marked broken only if such rows are in the last 7 days or exceed 1% of the last year.

## D15. Scoring and screen definitions (chosen by Claude under the owner's delegation)

The documents leave these open. All are untested starting points.

- Three months is 63 sessions, one month 21, six months 126. Liquidity is the median value traded over the last 126 sessions.
- "Pullback to the 20-day EMA": the day's low touches or goes under the average and the close is above it.
- World series changes are percent changes. A series older than 7 days is missing.
- Breadth: advance/decline is advances over all moves in the last 10 sessions. New highs and lows are against the previous 252 closes. It uses today's pool for past days too, so it flatters the past.
- A layer with nothing to score is missing, never 50. So is a sector comparison with fewer than 5 sectors, or a company with fewer than 5 sector peers.
- The sector adjustment to the India macro score is not applied until its links are tested.
- Derivatives and delivery percentage have no data yet and are shown as missing.
- **Open:** banks and lenders are rejected by the long-term screen, because the PRD names their measures but gives no limits.
- Red flags, the surveillance list and results dates show as "not checked" until the web search collection runs.

## D16. Web collection (chosen by Claude under the owner's delegation)

- Sectors come from Yahoo through `yfinance`, not one web search per company. This changes AUTOMATION.md.
- `/collect` runs in Claude Code on the owner's computer. A fixed daily schedule is set up with the other jobs in Step 8.
- The limits for what counts are in `config/collect.yaml`. A figure's quoted text must contain the number. The program checks this text, but cannot open the page to prove the quote is real.
- News tone and importance are Claude's judgement. Each score is also saved without news, so the value of news can be tested.

## D17. Backtest (chosen by Claude under the owner's delegation)

- Only price and world data have history, so the backtest tests the swing price filters, and a second version that also asks for 65 on the global, breadth, chart and volume layers. It does not test the full live score.
- The stock pool is re-ranked each month from the six months before it. Delisted companies are absent.
- Signal at a day's close, fill at the next open with 0.1% slippage each side. The order is cancelled if the open is at or below the stop. Target is set from the fill.
- The trailing stop follows the highest close at 2 x ATR. Stop counts before target on the same day.
- Walk-forward picks stop and target from the three years before each year. Settings are in `config/backtest.yaml`.
- No approved history exists for the long-term desk, so it is not backtested.

## D18. Changing the swing rules (owner chose "improve the rules first" on 31 December)

The list in `config/experiments.yaml` was written before running it. The best on 2011 to 2018 is run once on 2019 to 2026 and adopted only if it makes money after costs and beats Nifty 50. The first backtest had already shown those later years, including that the trailing stop hurt, so the judge step is not fully unseen.

## D19. Fake-money test (owner chose it on 31 December)

- Two swing accounts of Rs 5 lakh: `current` (live screen signals, PRD exits) and `patient` (`config/paper.yaml`). `patient` did not pass the experiment; it is tested, not adopted.
- Orders are written before the open and fill at that open with slippage and charges. An order written late is cancelled.
- Limits: 1% risk a trade (half in a down market), 10% a stock, 25% a sector, 8 holdings, no new buys after a 10% fall from the high.
- The ledger is local. Supabase and the web screens come later.

## D12. Price data source (closed: the owner has a Kite account)

Later on 30 December the owner confirmed they have a Kite account, so Kite CLI stays the price source and no Yahoo fallback is used. The Phase 1 check passed later that day: `tr doctor` reported a working session (Kite CLI 0.3.2).

## D20. Morning schedule

- A Windows task runs `tr morning` on weekdays at 06:05 India time (scripts/setup-morning-task.ps1). Daily bars are
  final only after 00:30 and orders must be written before the 09:15 open, so early morning is the only window.
- Kite sessions end every morning and only the owner signs in. The run waits until 08:30 and shows a reminder.
  Without a sign-in nothing is fetched and no new fake orders are written (old prices give no orders).
- News and facts: `/collect` as a Claude desktop scheduled task at 05:45. It needs the app open and the PC awake; a
  missed run happens once when the app next opens. Permission prompts are approved by the owner.

## D21. Simulator (Phase 5)

- Built as in ARCHITECTURE.md "Simulator": same-mood days drawn in blocks of 5, 10,000 paths, fixed seed, the backtest's
  exit order and costs, three variants, crash replays. A day keeps its real open, high and low, so overnight gaps are in.
- Shocks: only a market fall is added, with its chance and size measured from the Nifty's history. Its effect on a
  day already drawn from a falling market counts some falls twice, which errs on the side of caution.
- Not modelled yet, for lack of data to estimate them: crude or rupee moves, results misses (results within 2 sessions
  are vetoed anyway), thin liquidity (partly covered by double slippage). The long-term monthly range is not built.
- The simulator's verdict is shown and recorded with each fake order but does NOT block it. Whether it should is the
  owner's choice after the calibration test (`tr calibrate`).
- Risk limits (position, sector, holdings, 1% risk, 10% halt) were already enforced by the fake desk; now tested on
  thousands of random inputs.

## D22. What goes online (Phase 6)

- The database on this computer stays the record of everything. Online holds only the finished screens
  (`documents`), the journal and the kill switch, not one table for each item in ARCHITECTURE.md. No price history
  goes up beyond the chart window of shortlisted stocks.
- Supabase project `trading` (Mumbai, free), approved by the owner on 31 December. Only the user listed in
  `app_owner` can read; logged-out requests are refused (tests/sql/rls.sql, run against a local Postgres).
- The ledger is `paper_fills`; `reconcile` checks cash and holdings against it every morning.

## D23. Web app (Phase 7)

- React and TypeScript in web/app. It works on this computer without any account (`tr web`, this computer only) and
  online with a Supabase sign-in. Hosting it needs the owner's approval.
- Chart patterns and VWAP on the stock chart are not drawn.

## D24. Alerts and jobs (Phase 8)

- Telegram through the owner's own bot; without a token alerts are only logged. /pause is obeyed only from the
  owner's chat, at the next run.
- Morning covers the end-of-day job (prices are final only after midnight). Saturday: backup of everything that
  cannot be downloaded again, calibration, report; the first Saturday also the long-term scan.

## D25. Intraday desk (Phase 10)

- Live bars are Kite's one-minute candles, asked for again every minute, not the tick stream. A dropped connection
  or a missed minute repairs itself, and replay and live then use identical input. Cost: fills are on bar opens, so
  they are optimistic compared with real trading.
- Long only. Relative volume is the first 15 minutes against the same window over the last 20 days. One trade a
  stock a day. An entry counts only if the program was watching, with signals on, when the signal bar closed.
- "Nifty 100" is the 100 most traded stocks (D10). Stocks with results or a red flag close by are left out.

## D26. Annual report PDFs

- The owner asked to download annual reports and keep them for the program. They go in data/reports (never
  committed) as SYMBOL-FYyyyy.pdf. `tr reports`, the Data health screen and the Saturday message list what is needed
  and say when a newer year is out (expected by 30 September). `/collect` reads them; each figure records its pages.
- Figures from a report count from the day they are read, and stay current for 450 days (was 200, which would
  have dropped an annual figure before the next report existed). pe and valuation history are not in a report.

## D27. The owner's own fake buys, and report uploads

- The app has Fake buy, sell and cancel. A request goes to the database (never to a broker) and the computer fills
  it at the first market open after it was made, so it shows after the next morning run. It has its own Rs 5 lakh
  account ("mine"), with the same 10% a stock, 8 holdings and kill switch. With "sell automatically" it follows the
  plan's stop and target and the swing exits; without it, it is held until sold. The 25% sector limit is not applied.
- Each needed annual report has an Upload button. Files go to a private bucket (owner only, PDF, 50 MB), the
  computer saves them to data/reports and pypdf turns them into page-numbered text for `/collect`.

## D28. The owner's own plan, and phone notifications

- In the what-if screen the owner sets a stop, target and size and saves them. Fake buy uses them, and "Apply to my
  holding" changes a holding from the next open. In the owner's account exits are exactly those numbers (no trailing
  stop), still ending after the swing time limit. The score does not depend on them.
- Notifications are Web Push from the app itself (the owner does not want Telegram; it stays optional and off). The
  signing key is made on the computer (data/push_key.pem). They are sent only while the computer is running: after
  the morning run, and during market hours when a holding reaches or nears its stop or target (checked each minute
  from Kite's minute candles by the intraday task).
- A fake sell asked for in market hours is filled by the intraday task at the latest minute price (so an alert can be
  acted on). A stop that the day's prices had already reached counts first. Buys, and stop or target changes, still
  apply from the next open, because daily bars cannot say what came first.

## D29. Two share histories joined under one name, and the strategy retest

- The first test of the five daily strategies gave an impossible pool return, +52.0% a year for 2019-2026. The cause
  was price data, not a rule: some symbols appear to hold two different share histories joined together, so the close
  jumps many times over in one session (PRIVISCL in 2020 is the worst; WEWIN and a few others are smaller cases).
  This is read from the prices; no exchange record was checked.
- Fix: a stock's candles are cut wherever one close is more than double the last one (`broken_series_rise_pct` in
  `config/data.yaml`), and each piece is treated as its own stock. No strategy rule, number or pass mark changed. The
  limit was chosen after seeing the first result, to repair the comparison; it did not change any verdict.
- Known limits: a genuine doubling in one session is cut too. Large falls are left in, because real crashes and
  demergers missing from the price adjustments look alike, so some falls counted against the strategies are not real
  losses.
- Yearly return in 2011-2018 / 2019-2026, before and after the fix. All five fail, before and after.

| | First test | After the fix | Worst fall | Trades | Luck, first / after |
|---|---|---|---|---|---|
| Nifty | +7.4% / +11.0% | +7.4% / +11.0% | | | |
| Equal-share pool | +12.7% / +52.0% | +10.0% / +16.7% | | | |
| Volatility contraction breakout | +0.3% / +1.4% | +0.3% / +1.4% | 26% | 277 | 1.000 / 0.998 |
| Flag pullback | -6.2% / -7.1% | -6.2% / -7.1% | 70% | 2520 | 1.000 / 1.000 |
| Double bottom | -0.3% / +0.8% | +0.1% / +0.5% | 26% | 770 | 1.000 / 1.000 |
| Stage 2 breakout | +0.7% / +6.4% | +0.7% / +6.4% | 22% | 240 | 1.000 / 0.998 |
| Pullback to the 40-week average | +8.1% / +14.7% | +8.1% / +14.7% | 41% | 253 | 0.913 / 0.775 |

- Worst fall and trades are after the fix. Cross-check: leaving the affected stocks out completely instead of cutting
  them gives a pool of +10.4% / +16.5%, and all five still fail.

## D30. Live prices, and fake buys that fill at once

- In market hours (9:15 to 15:30) `tr intraday` (or `tr live`) reads Kite quotes every 15 seconds, fills the owner's
  fake buys and sells at the last price with slippage, acts on the owner's stops and targets, and publishes a small
  "live" document the app re-reads. It replaces the minute-candle selling of D28.
- On the day of a live buy the daily candle cannot stop it out, because its low may be from before the buy.
- Requests made outside market hours, or while the computer is off, still fill at the next open. The automatic
  strategies are unchanged: they only act at opens, as they were tested.

## D31. Entry, stop and target from the chart

The owner asked for levels that come from the chart, not from the last close. Rules, written before any test
(numbers in `config/strategies.yaml` under `levels`):

- Entry: the lowest swing high above the close within 10% (buy when the price rises through this resistance).
  With none, the highest price of the last 20 days.
- The buy is 0.5% through that level, so a stock that closed at its high is not "entered" at its close
  (added the same day, still before the test ran).
- Stop: 0.5% under the nearest swing low below the entry that is at least half a usual daily move away; never more
  than 8% below the entry.
- Target: the lowest swing high of the last year that pays at least 1.5 times the risk. With none, the height of the
  last 60 days added to the entry, if that pays 1.5 times; otherwise twice the risk.
- The buy waits 5 sessions for the entry. Sold at the stop, the target or after 20 sessions.

Test: the same swing signals and costs as the current method, 2011-2018 and 2019 onwards. The automatic accounts
switch only if the chart levels earn more a year in both periods with no larger worst fall. Until then they are shown
for the owner to use, labelled with the result.

Intraday, same date and also before testing (`levels.intraday`):

- Entry: the top of the first 15 minutes; yesterday's high instead when it sits less than 1% above that.
- Stop: just under the last swing low of today's 5-minute candles before the breakout, at least 0.4% under the
  entry; never below the bottom of the first 15 minutes (which is used when there is no such low).
- Target: the nearest peak of the last 120 days (or yesterday's high) paying at least 1.5 times the risk. With
  none, the opening range's height added to the entry if that pays 1.5 times; otherwise twice the risk.

Added the same day, before any test ran, after the owner asked for entries from patterns. The entry is the
nearest resistance above the last price, named for its pattern, 0.1% through it:

1. the lowest 5-minute swing high of today above the price: a double-bottom neckline when the lows on both
   sides of it are within 0.3% of each other, otherwise a pullback (flag) high;
2. with no such peak, the top of the first 15 minutes, or yesterday's high when that sits less than 1% above it.

Added after the owner asked for any useful chart pattern, again before any test (`levels.shapes`). Daily and
5-minute candles are searched for: double bottom, inverse head and shoulders, ascending triangle, rectangle,
bull flag, and cup and handle. The nearest unbroken one gives: entry through its breakout level, stop 0.5% under
its own floor (swing: at most 8% away), and target the pattern's height added to the entry, if that pays 1.5
times the risk (otherwise the target rule above). With no pattern, the rules above apply.

The automatic intraday account keeps the opening-range rule until this is shown to earn more.

## D32. The swing fake account moves to chart levels

After the D31 test (swing: chart levels -10.0% and -3.1% a year against -12.7% and -3.9%, worst fall smaller,
both still losing; intraday: worse than the opening range), the owner chose on 2026-12-31 to move the swing
account "current" to chart levels. Orders written before the change finish the old way. The "patient" account
and the intraday account are unchanged.

## D33. Uploaded annual reports are read automatically

A Windows task runs `tr reports read` every 15 minutes. It uses the Claude Code already signed in on the owner's
computer (their plan, no paid API), with no tools, so text inside a PDF cannot make it do anything. Each figure
must come with a line copied from its page; the code checks the line is there and holds the number, and does the
ratios and growth itself. It cannot tell whether a number came from the right column, so the app shows the page
number beside each figure. Reports cannot give pledged shares or the price against its own five years. The web
search run no longer loads figures from PDFs.

## News watcher (1 January 2027)

The owner asked for a free watcher with many feeds and Reddit. Reddit is left out: [new API access closed on 31 October 2026 and feeds ended on 13 November 2026](https://www.redditapis.com/reddit-api-shutdown) (a vendor's summary), and [Reddit removes remaining public access by March 2027](https://support.reddithelp.com/hc/en-us/articles/56522817019156-Changelog-December-10-2026). Feed addresses are from [feeder.co's list checked 25 December 2026](https://feeder.co/knowledge-base/rss-content/indian-news-rss-feeds/) and [SEBI's page](https://www.sebi.gov.in/rss.html); they are tried on the owner's computer before being relied on. NSE is excluded (D1). BSE's feed page could not be read, so it is not used yet.

## Combined signal, past test (1 January 2027)

Per year after costs, 2011-2018 and 2019-2026: Nifty +7.4 and +11.1; current swing method -10.0 and -3.0; only its picks the signal calls buy -7.7 and -0.9; the signal's own picks -5.9 and -2.4; those skipping stocks above the top Bollinger band -6.1 and -3.0. News and red flags are not in the test. The signal stays information only; recommendations are unchanged.

## Bands, the envelope-skip account and the chat (1 January 2027, owner's requests)

- Band study (`engine/backtest/bands.py`): of eight ideas, skipping swing buys above the 3% envelope did best (+1.8% and
  +2.5% a year against -10.0% and -3.0%), still behind the Nifty. The owner asked for it as a separate fake account
  (`envelope`), and for band signals to count in the combined signal (-2 above the envelope, -1 above the Bollinger
  band only, nothing below the bands) and be logged with each trade. The existing swing account is unchanged.
  Re-tested with these points: own picks made -4.5% (2011-2018) and +0.4% (2019-2026) a year, against -5.9% and
  -2.4% before; worst falls 37% and 44%. Still far behind the Nifty, so it changes no automatic trade.
- "Where it may pause" (`engine/backtest/stall.py`): each kind of level is compared with an ordinary price as far away.
  Study run 1 January 2027: no kind of level beat an ordinary price by the 5 points set beforehand (pattern targets
  came closest, about 4). Shown on stock pages as markers only; changes no trade or recommendation.
- Chat model: the owner wants one trained for finance. Candidate: OpenDataArena/ODA-Fin-RL-8B (Apache-2.0, built on
  Qwen3-8B). Its authors report 74.6 on nine finance benchmarks against 61.4 for Fin-R1 (arXiv 2603.07223). It is
  trained on finance exam questions, sentiment and calculations from filings, not on predicting prices or on Indian
  market data. To be tried on real questions from the owner's data before it is settled.

## Testing each signal and weighting it (1 January 2027, owner's request)

`engine/backtest/weights.py`, rule written before the first run: a signal is judged by the next 20 sessions against the
other stocks that day. Gap of 1.0% or more gets two points, 0.4% one point, and nothing if the gap is under two
standard errors (monthly figures). Weights come from 2011-2018 only and are checked on 2019-2026. Volume (a day at 1.5
times the 20-day average volume, up or down) is tested with the other eight and has no weight in the live signal until
then. Buy/Avoid and Hold/Exit are reported separately. Merging with stock picking is left for later.

Result (1 January 2027): every signal's gap was under the bar or under two standard errors in 2011-2018, so no signal
earned a weight and the live points are unchanged. Trend was the most promising (+0.31% then +0.97%). Heavy volume and
candle signals pointed the wrong way in both periods by a small amount. Buy beat Avoid by 0.40% and 0.57% over 20
sessions; trading the Buy picks made -5.4% and -1.1% a year against the Nifty's +7.4% and +11.1%.

## Machine learning ranking (1 January 2027, owner's request)

Written before any result. `engine/backtest/ml.py` ranks the month's liquid stocks by expected return over the next 20
sessions against the others. Factors: price and volume, chart and candle patterns, sector (today's labels), the Nifty,
India VIX, breadth, nine world series and the calendar. Left out: company figures, shareholding, news and red flags
(too little history) and FII/DII flows and delivery share (no free history we may use). Models: gradient-boosted trees
(the main one: suited to tables and to factors that only matter together) and ridge regression (to see whether the
trees add anything). Each year is predicted by a model trained only on earlier years whose 20 sessions had ended.
Traded monthly like momentum, with and without the market switch, after costs. A version passes only if it meets the
dashboard's pass mark (`daily.judge`) AND beats plain momentum in both periods. Four versions are tried, so one lucky
pass is possible. Delisted companies are missing from the prices, which flatters every version. Nothing trades on it.

**Result (1 January 2027): no version passes, and nothing changes in the app.** 90 factors, 261,169 cases, after costs and
slippage. A year, 2011-2018 then 2019-2026: the Nifty +7.4% and +11.1%; the pool (an equal share of every stock) +10.0%
and +16.8%. "Luck" is the chance that the lead over the pool is luck; the pass mark needs it to be small.

| Version | 2011-2018 | 2019-2026 | Worst fall | Trades | Won | Luck | Rank skill | Why it fails |
|---|---|---|---|---|---|---|---|---|
| Plain momentum | +19.4% | +31.4% | 52% | 503 | 54% | 0.009 | | fall |
| Plain momentum, market switch | +13.6% | +21.5% | 37% | 571 | 53% | 0.365 | | fall, luck |
| Boosted trees | +19.8% | +22.5% | 40% | 1,633 | 57% | 0.104 | +0.073, +0.066 | fall, luck, behind momentum in the second period |
| Boosted trees, market switch | +11.9% | +15.8% | 19% | 1,209 | 56% | 0.720 | same | behind the pool in the second period, luck, behind momentum |
| Ridge | +13.4% | +22.7% | 32% | 1,541 | 57% | 0.319 | +0.071, +0.054 | luck, behind momentum |
| Ridge, market switch | +7.9% | +12.1% | 26% | 1,204 | 55% | 0.928 | same | behind the pool in both periods, luck, behind momentum |

Skill lost when a group of factors is shuffled, first period then second:

| Group | Trees | Ridge |
|---|---|---|
| Price and volume | +0.060, +0.070 | +0.056, +0.056 |
| Market | +0.014, +0.019 | 0.000, +0.001 |
| Sector | +0.004, +0.002 | +0.011, +0.002 |
| Calendar | +0.002, +0.001 | 0.000, 0.000 |
| Patterns | 0.000, +0.001 | +0.004, +0.004 |
| World | -0.004, +0.001 | 0.000, 0.000 |

Look at the factors, years before 2019 only (83,413 cases). Strongest links with the next 20 sessions: swing_126 -0.062,
beta_126 -0.056, own_swing_126 -0.056, swing_21 -0.054, from_year_high +0.050, daily_range_swing_21 -0.049, daily_range
-0.045, momentum_12_1 +0.041, best_day_21 -0.041, return_252 +0.036, points +0.029, over_average_200 +0.028, sector_21
+0.027, band_width -0.026, sector_63 +0.025. Nineteen pairs move together at 0.9 or more, such as return_63 with
against_nifty_63 (1.00), macd with ema_12_over_26 (1.00) and return_252 with momentum_12_1 (0.96); ridge keeps one of each
such set. Most often missing: vix_change_21 (3%) and vix (2%).

Reading: a small, steady ranking skill in both periods, nearly all from price and volume, with calmer stocks and those near
their yearly high doing better. The simpler momentum rule made more in the second period. Missing delisted companies
flatter every line except the Nifty's.

## Fuller machine learning ranking (1 January 2027, owner's request)

Written while the first study was still running and before its result was seen. The owner asked for everything that
matters even slightly and is available, and for the most suitable model. `engine/backtest/ml_full.py` keeps every factor
of the first study and adds: each stock's own season (its lead over the Nifty after this date in earlier years) and its
sector's; days to and from the Budget, election results and Diwali, and to the monthly expiry; what its five closest
companions did; how it usually answers oil, the dollar, US shares, US yields and the rupee; how smooth its rise was; its
momentum without the market's part; its move on its busiest day of the quarter; the next pause level and how often it was
tested; the age and volume of its last breakout; and how much stocks move as one. Event dates count only within 30 days.

Model: an equal blend of boosted trees (averaged over three seeds) and ridge regression. For each year the trees' setting
is one of four, picked by how well it ranked the two years before, so the year being tested never helps to choose. Trees
suit tables with gaps and factors that matter only together; deep learning needs far more data than this. One model is
traded, with and without the market switch, so two versions are tried. The pass rule is the first study's. The same model
on the first study's factors shows what the added ones are worth; that is a comparison, not a third try.

Left out: company figures (3 companies), shareholding (two quarters), fund flows (since July 2026), news and red flags
(about a month), 15-minute prices (about 100 stocks) and weekly expiry (start date not confirmed).

Event dates: Budgets from Wikipedia's Union budget page (23 July 2024 from general knowledge: that page's summary said 22);
election results from Wikipedia's election pages; Diwali sessions from dhan.co's table of muhurat sessions; the move of
monthly expiry to Tuesday from NSE's change reported by Angel One and others.

**Result (1 January 2027): neither version passes, and nothing changes in the app.** 124 factors, 261,169 cases, run once
on the rules above. Columns as in the first study.

| Version | 2011-2018 | 2019-2026 | Worst fall | Trades | Won | Luck | Why it fails |
|---|---|---|---|---|---|---|---|
| Fuller model | +15.5% | +25.0% | 36% | 1,387 | 58% | 0.132 | fall, luck, behind momentum in both periods |
| Fuller model, market switch | +9.7% | +18.5% | 24% | 1,069 | 58% | 0.698 | behind the pool in the first period, luck, behind momentum |

Rank skill with every factor +0.066 and +0.063; the same model on the first study's factors only +0.082 and +0.059. So the
34 added factors lowered the skill in the first period and barely raised it in the second: no clear gain.

Skill lost when shuffled, first period then second: price and volume +0.035, +0.031; more price and volume +0.007, +0.016;
answers to the world +0.005, +0.002; market +0.004, 0.000; patterns +0.001, +0.003; more market +0.001, 0.000; calendar
0.000, +0.002; events 0.000, -0.001; sector -0.001, +0.001; world -0.001, -0.001; own season -0.003, +0.004; related stocks
-0.005, +0.004; pause levels -0.007, +0.002.

Strongest added factors on years before 2019: companion_strength -0.053, own_momentum +0.050, breakout_volume -0.048 and
own_season +0.034. Most often missing: breakout_volume 18%, years_2_to_3 17%, own_season 16%.

Reading: more factors of the kinds we hold do not help. Six machine learning versions have now been tried on these years, so
another try on the same prices would prove little.

## Chat in the online app (1 January 2027, owner's request)

The model stays on the owner's computer. The online app writes a question to the private Supabase table
`chat_questions` (owner only; viewers cannot read it), the 15-minute task's 20-second watch picks it up, and the answer
is written back as it grows. It needs the computer on and awake. Questions and answers, which can mention holdings,
are now stored in that private database.

Added before the first run, at the owner's request: the usual technical indicators (MACD, ADX, stochastics, CCI, money
flow, Aroon, channels, band width, Ichimoku lines, volume-weighted price, beta and others), each as a ratio. A look at
the factors uses the years before 2019 only and chooses nothing. Factors that move together (0.9 or more) are dropped
for ridge only, judged on each year's training data; boosted trees keep all of them, as repeated factors do them little
harm.

The chat's thinking step is off (`config/chat.yaml`). One comparison on the same question and data: 32 minutes with it
against about 18 without (worked out for a fresh start), with no worse an answer. One question is thin evidence.

The 23 July 2024 Budget date in `config/strategies.yaml` is confirmed by PIB (static.pib.gov.in, doc2024723352501.pdf).

## A fake account for the fuller model (1 January 2027, owner's choice)

The owner picked it from a decision card after seeing that it did not pass. It trades like the momentum account: monthly,
top 15, kept while in the top 30, no market switch, ₹5 lakh. The ranking is made as the study made it, from data up to the
month's last session and training cases that finished before that year. It takes about 40 minutes, is kept in
`data/model_ranking.json`, and is normally made by the first morning run of the month, which then takes about 40 minutes
longer. The weekly job only covers a ranking that run could not make. The board shows the past
test and says it failed. Judging it on new prices will need many months.

## Speeding-up strategy on the 20-day average (2 January 2027, owner's idea). Rules written before any test

The owner's idea: watch the rate of change of the slope of the 20-day average; buy when the rise speeds up, sell when
the average comes close to flat. The owner left the selling rule and the finer points to Claude. Numbers are in
`config/strategies.yaml` (`curve:`). They are judgement, not fitted.

- Unit: one "usual move" is the 14-day average true range (ATR). Slope: the straight line through the last 5 values of
  the 20-day average, in usual moves a day. Speed-up: slope today minus slope 5 sessions earlier, averaged over 3 days.
- Flat band: 1/30 of a usual move a day, used for both the slope and the speed-up.
- Buy: speed-up above the band for 3 days and not on the day before those; slope itself at least the band (the average
  is not still falling or flat); 50-day average higher than 10 sessions ago; close above the 20-day average by at most
  2 usual moves; Nifty above its 200-day average; the month's liquid pool of 500, strongest over six months first.
- Sell half when the speed-up is zero or less for 2 days. Sell the rest when the slope is under the band for 2 days,
  having reached it since the buy, or falling faster than the band for 2 days. Stop: 2 usual moves under the buy price.
- 1% of the account at risk a trade, 10% a stock, 10 stocks, 25% a sector. Buys at the next open, not if it opens more
  than 3% above the signal close.
- Compared with: selling everything when the speed-up stops; the same buys without the "not still falling" rule;
  Nifty, the pool and plain momentum. The account trades the first version whatever the test says (owner asked to start).
- Pass mark: the dashboard's (`daily.judge`), both periods, after costs. Three versions are tried. Delisted companies are
  missing and today's sector names are used for the past, both of which flatter the result.

**Result (2 January 2027): no version passes.** Run once on the rules above, after costs and slippage. A year, 2011-2018 then
2019-2026: the Nifty +7.4% and +11.1%; the pool (an equal share of every stock) +10.0% and +16.8%.

| Version | 2011-2018 | 2019-2026 | Worst fall | Trades | Won | Luck |
|---|---|---|---|---|---|---|
| Half when the speed-up stops, the rest when the average turns flat (traded) | -0.2% | +3.3% | 32% | 1,532 | 38% | 1.000 |
| Sell everything when the speed-up stops | -2.3% | +2.0% | 40% | 3,079 | 41% | 1.000 |
| First version, buying even while the average is flat or falling | -0.1% | +6.9% | 31% | 1,662 | 37% | 0.999 |
| Plain momentum, to compare | +19.4% | +31.4% | 52% | 503 | 54% | 0.009 |

All three trail the Nifty and the pool in both periods. Selling only part when the speed-up stops did better than selling
everything. Waiting for the average to stop falling before buying did not help. The fake account trades the first version,
as decided before the test; the third did better here, but choosing it now would be picking by the result.

## Average lengths 2 to 10 days for the speeding-up strategy (2 January 2027, owner's request). Written before the run

Only the length of the average changes (other rules as above, first version). All nine and the 20-day are
shown. The length is picked by the yearly return in 2011-2018 and then judged on 2019-2026. Nine more tries raise the
chance of a lucky result. The account keeps 20 days unless the owner asks to change it.

**Result (2 January 2027): no length passes.** Run once, after costs and slippage. A year; the Nifty made +7.4% and +11.1%,
the pool +10.0% and +16.8%. The chance that a lead over the pool is luck was 1.000 for every length.

| Days | 2011-2018 | 2019-2026 | Worst fall | Trades | Won |
|---|---|---|---|---|---|
| 2 | -9.2% | -3.4% | 66% | 3,519 | 37% |
| 3 | -11.3% | -2.0% | 68% | 3,296 | 37% |
| 4 | -9.8% | +2.6% | 62% | 3,053 | 38% |
| 5 | -3.6% | -2.2% | 44% | 2,883 | 38% |
| 6 | -5.2% | -6.0% | 63% | 2,720 | 38% |
| 7 | -6.7% | -1.5% | 57% | 2,532 | 38% |
| 8 | -4.8% | -1.1% | 50% | 2,372 | 38% |
| 9 | -5.0% | +0.4% | 44% | 2,238 | 38% |
| 10 | -4.9% | +3.8% | 45% | 2,067 | 39% |
| 20 | -0.2% | +3.3% | 32% | 1,532 | 38% |

Of 2 to 10 days, 5 was the best in 2011-2018; it then lost 2.2% a year in 2019-2026. The 20-day average beat all nine in the
first period and fell least; only 10 days did slightly better in the second. Shorter averages trade far more often, which
adds costs. The other rules were written for 20 days and were not adjusted to each length. The account keeps 20 days.

## The watcher catches events about no one company (2 January 2027, owner's request)

A war was in the news and the app showed nothing: the watcher kept only headlines naming a followed company, and the
news run is weekdays only. Now headlines matching the `market:` topics in `config/watch.yaml` (war, oil and metals,
rates, government and trade, economy figures, markets, unrest, disasters) are kept, shown on the Today screen, given to
the chat, and an urgent one alerts the phone at most once per topic in 6 hours. World feeds were added. All feeds are
read at least every 10 minutes while the computer is on. Limits: keywords miss events worded another way, headlines are
unchecked, and nothing runs with the computer off. Events change no score or trade.

## Same-day closing prices on screens (2 January 2027, owner's request)

The market-hours run now saves the close of both stock pools and everything followed as the market shuts, and reads it
again at 16:30, with a phone note if a price is missing or it could not be read. The figures are marked provisional and
are for screens only. D14 is unchanged: the daily candle used by screens and fake orders is still stored from 00:30 the
next day. `tr close` does the same read by hand. It needs the computer on at 3:30 and the day's Kite sign-in.

At the owner's request it covers every stock, not only the pools: closes of the others go in a second list (`closes`),
and their daily candles are downloaded after the 16:30 check, and after the morning run when that ends early enough.

## News counts in verdicts, ideas and the fake accounts (2 January 2027, asked by the owner)

Rules in `config/news.yaml`, code in `engine/news/impact.py`.
- A stock's news points (-2 to +2) = its company's news + events touching its Yahoo industry + market-wide danger.
- The points are added to the verdict. At -2 the stock is no idea and no fake account buys it.
- Fake accounts sell on news only for a story the morning run opened and rated very bad (tone -2, importance 2 or more).
  A keyword headline or an industry event never sells on its own. The owner's own holdings are never sold by this.
- Industry effects follow commonly reported links (oil: producers gain, airlines, refiners and chemicals lose; repo cuts
  help lenders, property and car makers; a weaker rupee helps software and drug exporters; war helps defence, hurts
  airlines and travel). They are assumptions, not measured here, and Yahoo industries do not separate exposure within one.
- **Not tested on past prices:** no headline history is stored. The accounts' live results now include this filter, so
  they no longer match the tested rules exactly. Intraday uses news as known at the day's open.
- A stock whose industry an event helps is not given the market-wide minus point (the owner expects some stocks to gain).
- Idea cards (swing and intraday) show the news points and why; good news ranks a stock higher among those in the same state. The fake accounts' order of buying is unchanged (decided by the coordinator under the owner's request).

## News words widened (2027-01-02)

The owner asked why war headlines showed "no stock rule matches it". "Iran war", "strikes on Iran" and
"West Asia tensions" now count as war headlines without an action word, and a threat, risk or deadline against
Gulf oil shipping counts as "oil supply cut off". War still needs 3 such headlines and `unless` words still
rule a headline out. Not tested on past prices: no headline history is kept.

## PB EMA band: rules written before any result (2027-01-02)

The owner asked to test the TradingView indicator "PB EMA". Its page gives no lengths, entry, exit, stop or
results, and the code is protected. The owner's screenshot shows "PB-EMA 200 high close": a band between the
200-day EMA of daily highs (top) and of daily closes (bottom). **The buy and sell rules below are ours, not the
author's.** Long only, daily candles, same stock pool, market filter, liquidity floor, charges, slippage, size
per trade and pass mark as the other swing tests. Numbers are in `config/strategies.yaml` (`ribbon:`).

- Setup: the band's lower line is higher than 20 sessions ago, and at least 15 of the previous 20 closes were
  above the band.
- Buy: today's low reaches the band and today closes above it. Buy at the next open.
- Versions: that first touch, or only a second touch (another low reached the band in the 60 sessions before
  the previous 5).
- Stop: 1 ATR below the band's lower line on the signal day.
- Sell: at the next open after a close below the band. Versions: that only, or also a target of twice the risk.
- Four versions in all. One is picked on the first test period and judged on the second.

Result (2027-01-02, run on the owner's price history, costs and slippage included, delisted companies missing):
no version passes. Best was "second touch, sell on a close below the band": +10.4% a year in 2011-2018 (Nifty
+7.4%, same stocks held equally +9.9%) and +20.9% in 2019 onwards (Nifty +11.1%, equal +16.8%), worst fall 34%,
497 trades, 21% won. It fails only on luck: a lead this size over the pool appears by chance 45% of the time.
The other three versions lost to Nifty in both periods. Nothing about picks or fake accounts changed.

The owner said to test it with fake money (2027-01-02). "Second touch, sell on a close below the band" is the
account `pb_ema` with its own fake Rs 5 lakh, beside the other swing strategies. The daily run works the band
out from about 1,500 days of prices (900 was too few: the band had not settled), not the whole history the study used, so a signal at the very edge of the
band can differ slightly. It is judged on new prices only.

## Reel study: VWAP and 9/11 EMA on 3-minute candles, rules written before any result (2027-01-02)

The owner sent instagram.com/reel/De4yCFVklJr and asked to try it. Spoken: 3-minute candles, VWAP and EMA 9;
buy when a candle dips below VWAP and pushes up through the EMA, the mirror to bet on a fall; leave when a candle
breaks back through the EMA. The settings shown in its test differ: EMA 11, a filter ATR14 / ATR50 at most 1.1,
and 2 more tries after a first loss; no stop. It shows US options or futures; we test NSE shares. Nothing here
changes picks or accounts. **Where the reel is silent the choice is ours** (numbers in `config/strategies.yaml`, `vwap_ema:`):

- 3-minute candles built from stored one-minute candles, 09:15 to 15:30. VWAP restarts daily on the typical price.
  EMA and ATR run on across days.
- Buy signal: the candle's low is under VWAP, its close is above both VWAP and the EMA, and it pushed up through
  the EMA (it opened at or under it, or the candle before closed at or under it). Bet on a fall: the mirror.
- Signals count from 09:30 to 14:30. Enter at the next candle's open. Leave at the open after a candle closes back
  across the EMA, or at 15:10. No stop, as in the reel's test.
- Per stock per day: one trade, and after a loss (after charges) up to 2 more. A win ends that stock's day.
- The filter is on in all versions. Four versions: EMA 9 or 11, buying only or both ways.
- Every stock with one-minute history (103; they were chosen for being heavily traded recently, which flatters).
- Money: Rs 50,000 a trade (10% of a desk), intraday charges, 0.1% worse price each side. Reported per trade,
  before and after costs, for 2015-2018 and 2019 onwards. No account is simulated: too many signals at once.
- **Pass:** average result per trade after costs above zero in both periods, and in each period fewer than 5 in
  100 reshuffles of whole days give an average at or under zero.

Result (2027-01-02, run on the owner's minute data; 101 stocks have volume, not 103): all four versions fail.
The average trade lost money even before costs (about -0.05% in 2015-2018 and -0.03% from 2019) and about
-0.34% to -0.36% after charges and slippage; 8 to 9% of trades won after costs. A first run would have read
the stored UTC times as Indian time; that was fixed before any result was seen, with the rules unchanged.
Nothing about picks or accounts changed.

## Reel study: opening-range break (instagram.com/reel/DfSrReMvVSM), rules written before any result (2027-01-03)

The owner wrote "Test this". The reel is an advert for a backtesting tool on NAS100, 5-minute candles. It shows
(A) "original": the first 15 minutes are the range, a 5-minute close outside sets the direction, enter when price
comes back, stop at the other side, target 2 times the risk; and (B) its own version: enter on the break, only
with the two-week trend, stop at 3/4 of the range, target 3 times the risk. B was picked from 13,824 versions
with no unseen period shown, so its claimed figures flatter it. Our data is an outside test. Nothing here
changes picks or accounts. **Where the reel is silent the choice is ours** (`config/strategies.yaml`, `opening_range:`):

- Range: 09:15 to before 09:30. Days with fewer than 10 one-minute candles in it are skipped.
- The first 5-minute close outside the range, from 09:30 to 14:30, sets the day's direction. One trade a day.
- A: buy (or bet on a fall) when a later one-minute candle touches the broken level, at that price, or at its
  open if it opens past it. Dropped if a 5-minute candle closes beyond the other side first, or after 14:30.
- B: enter at the next open. "Two-week trend": yesterday's close against the close 10 sessions before it. A break
  against that trend means no trade that day. Stop distance is 0.75 of the range height from the entry.
- Stops and targets are watched on one-minute candles; if both are hit in one, the stop counts. A candle opening
  past the stop fills at its open. The entry candle can stop a trade out but not win it. Anything left is closed
  at 15:10.
- Each version both ways and buying only, on the stocks with minute history, and separately on NIFTY 50.
- Stocks: Rs 50,000 a trade, intraday charges and 0.1% worse price each side. NIFTY 50 cannot be bought itself,
  so it is shown before costs only.
- Periods 2015-2018 and 2019 onwards. **Pass:** average per trade above zero (after costs for stocks) in both,
  and in each fewer than 5 in 100 reshuffles of whole days at or under zero.

Result (2027-01-03, run on the owner's minute data, 101 stocks and NIFTY 50): no version passes. After costs all
four lose 0.22% to 0.35% a trade in both periods (29% to 38% won). Before costs they average -0.04% to +0.08% a
trade, less than the 0.31% a trade that charges and slippage cost. On NIFTY 50, before any cost, no version is
above zero beyond luck in both periods. Bets on falls did better before costs than buys; that split was looked at
after the results, so it is a lead to test on new prices, not a pass. Nothing about picks or accounts changed.
