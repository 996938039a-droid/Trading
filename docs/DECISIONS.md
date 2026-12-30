# Decisions

Each entry is a proposal until the owner approves it.

| ID | Question | Proposal | Status |
| --- | --- | --- | --- |
| D1 | NSE's terms forbid automated collection and simulation use | Take nothing from NSE's website unless NSE agrees in writing | Waiting for owner |
| D2 | May Kite price history be kept on the owner's computer for private research and fake trading? | Ask Zerodha in writing; build with made-up data until they answer | Waiting for owner |
| D3 | Web app or Claude artifact? | Artifact first, with results kept in Supabase so a web app stays possible | Waiting for owner |
| D4 | Where do company fundamentals come from? | CSV import; start the long-term desk last | Waiting for owner |
| D5 | How much fake money per desk? | Rs 5 lakh each | Waiting for owner |
| D6 | The 10% position cap overrides the risk rule | Keep the cap | Waiting for owner |
| D7 | Gaps in the written rules | The small definitions below | Waiting for owner |
| D8 | Paid services | Use none: news tagging off, fundamentals by CSV | Owner asked for free on 30 December |

## D1. NSE website data

**Effect.** Delivery %, bulk deals and participant open interest are left out. The flows layer uses NSDL figures. Missing parts are dropped and the rest of the layer rescaled, as ANALYST_RULES.md already does for whole layers.

**Gap that remains.** The surveillance-list veto has no approved source. Until one exists, every signal says "surveillance list not checked", and the owner checks the stock on NSE's site before acting on anything. NSE filings have the same problem, so the auditor, fraud and default vetoes rely on news and BSE filings if BSE's terms allow it. The "results within 2 sessions" block has the same gap: until a permitted results calendar is confirmed, the owner types in results dates for stocks that pass, and an idea without one says "results date not checked".

## D2. Kite price history

The terms and the forum replies conflict (see RESEARCH.md). Phase 1 and the calculations in later phases can be built and tested on made-up data, so nothing waits yet. Real data ingestion in Phase 2 waits for the answer. If the answer is no, the free alternative is fetching only what each run needs and not keeping it, which would make minute-level backtests impractical.

Message for the owner to send, from the email address on their Zerodha account:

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

Free automatic fundamentals were not found. The long-term rules need ROCE, debt, three years of growth, cash flow, pledge and five years of valuation. Screener's export needs a paid plan, so it is not used. The owner fills a CSV from company results for stocks that pass the other filters. Swing gives fundamentals only 5% weight and ownership 3%, so it can start without them.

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

The owner asked for free APIs and data. Nothing paid is used. News tagging with the Claude API (Step 9) stays off: headlines are shown with links, and the News layer (7% of the swing score) is dropped and the other weights rescaled. A vetoed event, such as fraud or an auditor resigning, is then checked by simple keyword match and by the owner.
