# Research before building

Checked on 30 December 2026. Nothing here is legal advice.

**Status words.** *Verified*: read on the official page, or a real sample was read. *Unverified*: documented, but not tested with a real sample, or the terms are unclear. *Unavailable*: no usable free source found.

**How it was tested.** The build machine's network could not reach market sites directly, so samples were read through a web reader. Nothing was tested against a Kite session, because only the owner can sign in. Commands for the owner are at the end.

## The three findings that matter most

1. **NSE's website terms forbid what the plan does with NSE files.** They prohibit [systematic or automated collection, storing without written permission, and any "virtual trading or simulation" use](https://www.nseindia.in/static/nse-terms-of-use), with no exception for individuals. Content offered for download may be copied, but the simulation ban still covers it, so downloading by hand does not solve this. See D1.
2. **Zerodha's terms on keeping price history are unclear.** The [Kite Connect terms](https://kite.trade/terms) say not to "build databases, or otherwise create permanent copies". One forum reply says [personal storage is fine](https://forum.kite.trade/t/permission-to-store-kite-connect-historical-data-locally-for-personal-backtesting/15504), and another poster in the same thread says staff ruled it out elsewhere. A [similar question](https://forum.kite.trade/t/is-private-local-storage-of-kite-data-for-personal-backtesting-and-paper-tracking-allowed/15471) was sent to email. The architecture stores full history locally, so this needs a written answer. See D2.
3. **Market hours changed.** Futures and options stocks now close through an auction. Since 7 December 2026 [normal trading runs to 15:30, the auction to 15:45, and Zerodha squares off intraday positions at 15:25](https://support.zerodha.com/category/trading-and-markets/trading-faqs/general/articles/closing-auction-session). The PRD's 15:10 exit and 14:30 last entry still work.

## What costs money

The owner wants free data and services, so anything paid is left out by default.

| Item | Cost | Free choice |
| --- | --- | --- |
| Kite CLI quotes, history and streaming | Free | Use it. The [paid Kite Connect plan (Rs 500 a month)](https://support.zerodha.com/category/trading-and-markets/general-kite/kite-api/articles/kite-connect-api-faqs) is for building your own API app; its free tier has no history, so do not switch to that route |
| Fundamentals through Screener's export | Paid plan | Type or import a CSV from company annual reports and results, only for stocks that pass the other filters |
| News tagging through the Claude API (Step 9) | Pay per use, a few rupees a day | Leave it off. Show free headlines with links, and drop the News layer from scores |
| FRED, MoSPI, SEBI and Pulse feeds, yfinance, NSDL | Free | Use, within their terms |
| Supabase | Free plan is enough; pauses after a week idle | The daily job keeps it active. The free plan allows two active projects |
| Claude artifact, or Vercel or Cloudflare Pages | Free on an existing Claude plan, or free tier | No new cost |
| Telegram bot, Python libraries, web libraries | Free | No new cost |
| Zerodha account | Account and yearly holding charges may apply | Already needed for Kite CLI |
| Licensed market data vendor | Paid | Not proposed |

If Kite CLI stops being free or refuses history, the project stops at that step and asks before anything is bought.

Later update: AUTOMATION.md replaces the manual routes in this file, including news tagging through the paid API.

## Prices and account: Kite CLI

| Item | Finding | Source | Status |
| --- | --- | --- | --- |
| Cost | Free, no Kite Connect subscription. The announcement shows price history being downloaded | [Zerodha announcement](https://zerodha.com/z-connect/featured/introducing-kite-cli) | Verified as announced; minute candles not yet run |
| Version and licence | 0.3.3, MIT; Windows x86_64 supported | [Repository](https://github.com/zerodha/kite-cli) | Verified |
| Session | Expires about 06:00 IST daily; sign-in cannot be automated | [Troubleshooting](https://github.com/zerodha/kite-cli/blob/main/docs/guide/troubleshooting.md) | Verified |
| Rate limits | Quotes 1 a second; history 3 a second; other 10 a second; 3,000 instruments per stream | Same | Verified |
| Quote size | 500 instruments per `quote`, 1,000 per `ltp` or `ohlc` | [Market data guide](https://github.com/zerodha/kite-cli/blob/main/docs/guide/market-data.md) | Verified |
| Candle fields | time, open, high, low, close, volume, open interest if asked | [Historical API](https://kite.trade/docs/connect/v3/historical/) | Verified |
| Days per history request | minute 60; 3, 5 and 10 minute 100; 15 and 30 minute 200; 60 minute 400; day 2,000 | [Forum post](https://forum.kite.trade/t/historical-data/15503) | Unverified |
| History depth | Day candles from the 1990s, minute candles from 2015, varying by stock | Same | Unverified |
| Split and bonus adjustment | Not stated in the official page | None | Unverified |
| Instrument list | About 90 MB a day, no sign-in needed, refreshed 07:00 IST | [Market data guide](https://github.com/zerodha/kite-cli/blob/main/docs/guide/market-data.md) | Verified |
| Fundamentals | Not offered | [Announcement comments](https://zerodha.com/z-connect/business-updates/introducing-kite-cli) | Verified |
| Showing data to others | Not allowed | [Zerodha support](https://support.zerodha.com/category/trading-and-markets/general-kite/kite-api/articles/can-i-use-historical-and-live-data-taken-from-kite-connect-api-on-other-platforms) | Verified |

**First download, estimated from the unverified limits.** Minute bars for 100 stocks from 2015: about 73 requests each, 7,300 in all, about 40 minutes at 3 a second. Daily bars for 500 stocks from 2000: about 5 each, 2,500 in all, about 14 minutes.

**Command aliases** such as `order`, `gtts`, `api` and `pf` exist. The guardrail blocks the ones that can write.

## Indian market data

| Data | Source | Fields seen or documented | Limits and terms | Fallback | Status |
| --- | --- | --- | --- | --- | --- |
| Delivery %, bulk deals, participant open interest | NSE reports | Daily CSV files | NSE terms above | Leave out and rescale (D1) | Unverified, blocked by terms |
| Surveillance lists | NSE | Not sampled | NSE terms above | None found; see D1 | Unverified, blocked by terms |
| Foreign fund flows (FPI) | [NSDL](https://www.fpi.nsdl.co.in/web/Reports/Latest.aspx) | Date, route, gross purchases, gross sales, net in Rs crore and US$ | Confirmed figures lag by a trading day; terms not found | Manual entry | Unverified: the sample read was an old saved copy |
| Domestic fund flows (DII) | NSDL, [since June 2026](https://www.kotakneo.com/news/stocks/nsdl-daily-dii-investment-reporting/) | Mutual funds, insurers, banks and others | Address and terms not found | Manual entry | Unverified |
| Index members (Nifty 100, 500) | [Nifty Indices](https://www.niftyindices.com/) | Not sampled | Terms not checked; past members not found free | Owner downloads the list after each [index change](https://niftyindices.com/resources/index-rebalancing-schedule) | Unverified |
| Company filings | [NSE RSS feeds](https://www.nseindia.in/static/rss-feed), 23 feeds including announcements, results, board meetings, insider trading, shareholding | Feed list read | Offered for RSS readers, but the site's general terms still apply | BSE announcements (terms not checked) | Unverified |
| India VIX, Nifty and sector indices | Kite CLI | Same candle fields | As Kite | None | Unverified |
| Futures open interest | Kite CLI | Candles with open interest | Expired futures: daily candles only | Drop the layer | Unverified |
| Trading holidays 2027 | [NSE circular 173/2026](https://nsearchives.nseindia.com/content/circulars/CMTR78111.pdf) | 26 Jan, 10 Mar, 22 Mar, 26 Mar, 14 Apr, 15 Apr, 19 Apr, 17 May, 16 Jun, 29 Oct (evening session that day) | Yearly circular | Manual entry | Verified |
| Fundamentals | [Screener CSV export](https://support.screener.in/article/28-export-screen-results) | Up to 50 chosen columns, exchange codes, industry | Paid plan only; [personal, non-commercial viewing](https://www.screener.in/guides/terms); no API | Manual CSV from annual reports | Unverified |
| GIFT Nifty | Broker and media pages only | None | No official free feed found | Leave out and say so | Unavailable |

NSE now redirects nseindia.com to nseindia.in. Any saved address should expect that.

## Macro, global and news

| Data | Source | Fields seen or documented | Limits and terms | Fallback | Status |
| --- | --- | --- | --- | --- | --- |
| Inflation, factory output, GDP | [MoSPI API](https://api.mospi.gov.in/API/CPI%20API%20User%20Manual.pdf) and [eSankhyiki](https://esankhyiki.mospi.gov.in) | CPI by group from 2013; CSV or JSON | Free sign-up; login token lasts 15 minutes; 10 rows without one; manual describes the older 2012-base series | Manual entry, monthly | Unverified |
| Release dates | [MoSPI calendar](https://www.mospi.gov.in/uploads/documents/releaseCalender/1796812454321-ARC%202026-27%20updated%20till%20November%202026.pdf) | Not opened | Public PDF | Manual entry | Unverified |
| Repo rate, reserves | RBI | No documented API found | Changes a few times a year | Manual entry (recommended as primary) | Unavailable as an automatic feed |
| PMI | [S&P Global press releases](https://www.pmi.spglobal.com/Public/Home/PressRelease/34a8ea5e72344d67b53be4272346e171) | Not opened | Copyrighted releases | Manual entry (recommended as primary) | Unverified |
| GST collections | Government release | Not sampled | None | Manual entry (recommended as primary) | Unverified |
| World indices, rupee, Brent, US VIX | [yfinance 1.9.0](https://raw.githubusercontent.com/ranaroussi/yfinance/main/README.md) | Not sampled | Unofficial; Yahoo's data is for personal use only; can break or block | FRED for US series | Unverified |
| US yields, dollar, VIX, Brent | [FRED API](https://fred.stlouisfed.org/docs/api/terms_of_use.html) | Not sampled | Free key; must show a FRED notice in the app; third-party series personal use only | yfinance | Unverified |
| Regulator news | [SEBI RSS](https://www.sebi.gov.in/sebirss.xml) | title, description, link, pubDate; 30 items over 8 days | Dates have no time of day | SEBI website | Verified |
| Market news | [Pulse feed](https://pulse.zerodha.com/feed.xml) | title, description, link, guid, pubDate; over 120 items covering about 3 days | Terms not found; no history, so store links from day one | Publisher feeds | Verified |

A SEBI date has no time, so an item counts as known only from the next session. This avoids look-ahead.

## Charges (Zerodha, NSE)

Source: [zerodha.com/charges](https://zerodha.com/charges). Verified. Recheck with `kite margins charges`.

| Charge | Delivery | Intraday |
| --- | --- | --- |
| Brokerage | 0 | Lower of 0.03% and Rs 20 per order |
| Securities transaction tax | 0.1% on buy and sell | 0.025% on sell |
| Exchange | 0.00307% | 0.00307% |
| SEBI | Rs 10 per crore | Rs 10 per crore |
| Stamp duty (buy) | 0.015% | 0.003% |
| GST | 18% of brokerage, exchange and SEBI charges | Same |
| Depository charge (sell) | Rs 15.34 per stock per day sold | None expected |
| Forced square-off by Zerodha | Not applicable | Rs 50 per order |

The April 2026 transaction tax rise covered [futures and options only](https://zerodha.com/marketintel/bulletin/445377/revision-in-stt-securities-transaction-tax-from-1st-april-2026). Income tax on gains is not included in any result.

## Rules on fake trading

SEBI limits [exchanges and brokers sharing live prices with virtual trading platforms](https://nsearchives.nseindia.com/content/circulars/COMP62283.pdf), and since July 2026 sets a [30-day delay for investor education use](https://taxguru.in/sebi/norms-sharing-usage-price-data-educational-purposes.html). Both are addressed to exchanges, depositories and intermediaries. Neither text addresses one person's private use. Status: unverified, so it is included in the question to Zerodha (D2).

## Software and services

| Item | Version or limit | Licence or cost | Status |
| --- | --- | --- | --- |
| pandas, numpy | 3.1.2, 2.6.0 | BSD | Verified |
| duckdb, pyarrow | 2.0.1, 27.0.0 | duckdb licence not shown by the package index; pyarrow Apache-2.0 | Verified |
| httpx, pydantic, typer, PyYAML, feedparser, pytest | 0.29.0, 2.14.4, 0.33.0, 6.0.5, 6.0.14, 9.2.0 | BSD or MIT | Verified |
| lightweight-charts, React, Vite | 5.4.0, 19.3.1, 8.4.6 | Apache-2.0, MIT, MIT | Verified |
| [Supabase free plan](https://supabase.com/pricing) | 500 MB, 5 GB traffic, 2 active projects, pauses after a week idle, no backups | Free; Pro from $25 a month | Verified |
| [Telegram bot](https://core.telegram.org/bots/faq) | About 1 message a second to one chat | Free | Verified |
| [Claude API](https://platform.claude.com/docs/en/about-claude/pricing), Haiku 5.5 | $0.10 in, $0.50 out per million tokens; half price in batches | Pay per use | Verified |

News tagging estimate: 200 items a day at 1,500 tokens in and 200 out costs about $0.05 a day before batch savings.

## Dashboard as a Claude artifact

See D3 in DECISIONS.md. Status: feasible; the live link to Supabase is unverified until a trading database exists.

## Guardrail check

The hook blocked a sample order command when fed to it directly, and 67 tests pass without running `kite`. It has not been seen blocking inside a live Claude Code session: accept the folder trust prompt when first opening the project, then ask Claude to run `echo test --confirm` and check that it is refused. It needs Node.js installed and a current Claude Code, since older versions let the command through if the hook cannot start.

## What the owner can run to verify Kite

After signing in with `kite auth login`, run these in your own terminal. All are read-only.

```
kite doctor
kite --json market resolve NSE:RELIANCE
kite --json historical candles --instrument-token TOKEN --interval day --from "2000-01-01 00:00:00" --to "2005-06-01 00:00:00"
kite --json historical candles --instrument-token TOKEN --interval minute --from "2015-02-02 09:15:00" --to "2015-02-10 15:30:00"
kite --json historical candles --instrument-token TOKEN --interval day --from "2024-10-01 00:00:00" --to "2024-11-15 00:00:00"
```

Replace TOKEN with the `instrument_token` from the second command. The third and fourth show how far history goes. The last covers Reliance's 1:1 bonus in October 2024: prices that halve overnight mean the data is not adjusted.
