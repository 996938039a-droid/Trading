# Chart-pattern strategies

Written before any of them was tested. Numbers are in `config/strategies.yaml`. All are buy only, with fake money,
each in its own Rs 5,00,000 account. An order is written after the close and fills at a later open.

Every swing and long-term strategy: picks from the 500 most traded stocks (ranked from earlier months only), buys
only while Nifty is above its 200-day average, risks 1% of the account to the stop, puts at most 10% in one stock,
skips a stock that opens below the stop or more than 3% above the signal close, and takes the strongest stocks first.

## Swing (days to weeks)

1. **Volatility contraction breakout.** Trend: close above the 50, 150 and 200-day averages, in that order, the
   200-day rising, at least 25% above the year's low and within 25% of its high, stronger than 70% of stocks.
   Pattern: three 10-day ranges, each tighter than the one before, the last no wider than 10%, on quieter volume.
   Entry: close above the last 10 days' high on 1.5 times usual volume. Stop: low of the last range (skip if more
   than 8% away). Exit: close below the 50-day average, or 60 sessions.
2. **Flag pullback.** A rise of 15% or more within 20 days, then 3 to 10 days of pullback giving back at most half,
   on quieter volume, reaching the 20-day average and holding the 50-day. Entry: a bullish engulfing candle, a
   hammer, or a close above yesterday's high. Stop: low of the pullback (at most 8%). Target: twice the risk. 20 sessions.
3. **Double bottom.** Two swing lows within 3% of each other, 10 to 60 days apart, with at least 8% between them
   and the neckline, in a stock above its 200-day average. Entry: first close above the neckline on 1.5 times usual
   volume. Stop: the second low (at most 8%). Target: the pattern's height added to the neckline, only if that is
   at least 1.5 times the risk. 60 sessions.

## Long term (months)

4. **Stage 2 breakout (weekly).** A base of 26 weeks no deeper than 35%, then a weekly close above it on twice the
   10-week volume, above a rising 30-week average. Stop: just under the average (at most 15%). Exit: a weekly close
   below the 30-week average.
5. **Pullback to the 40-week average (weekly).** Up at least 20% over a year, the 40-week average rising. The week
   dips to within 3% of it and closes up. Stop: 8% under the average (at most 15% below the price). Exit: a weekly
   close 5% below the average.

Company figures do not filter these two, because there is no history of them to test against.

## Intraday (same day)

The opening range breakout (the existing intraday desk), plus, on the same list of busy stocks:

6. **VWAP pullback.** After 30 minutes, a stock that has stayed above its day's average price (VWAP) pulls back to
   it and then closes above the last 5 minutes' high. Stop: low of the last 10 minutes. Target: twice the risk.
7. **Yesterday's high breakout.** A one-minute close crosses yesterday's high on twice the usual minute volume,
   above VWAP. Stop: low of the last 10 minutes. Target: twice the risk.

Both skip a stop closer than 0.3%, where charges would eat the trade. All are closed by 15:10.

## Pass mark

A swing or long-term strategy passes only if, in 2011 to 2018 and again in 2019 onwards, it earns more a year
after charges and slippage than both Nifty 50 and an equal share of the same 500-stock pool, never falls more than
35% from a peak, makes at least 100 trades in all, and its monthly lead over the pool is unlikely to be luck
(resampled, under 1 chance in 100, because 5 strategies are being tried). The pool comparison matters: delisted
companies are missing, which flatters the pool and the strategy alike.

Intraday has no written pass mark, because when this was written only about 60 days of minute prices were thought
to exist. That was wrong: there are about 11 years (January 2015 onwards), and all three intraday rules were replayed
on them after this was written (see "Intraday results" below).

Limits: 2019 onwards has been seen in earlier swing tests, and 14 swing variants were already tried. These patterns
are a mechanical reading of what traders describe; a person judging a chart by eye is not being tested.

Pattern ideas follow the public descriptions of Minervini's trend template and contraction pattern, and
Weinstein's stage analysis. The exact numbers are our own choices.

## Intraday results (replayed 31 December 2026, rules unchanged)

January 2015 to 30 December 2026, Rs 5,00,000 each. The stock list is today's busiest stocks, which flatters the past.

| Rule | Result | Trades | Won | Loss, of which charges |
|---|---|---|---|---|
| Opening range breakout | -87.4% | 8,256 | 38% | Rs 4.37 lakh, Rs 1.52 lakh |
| VWAP pullback | -84.4% | 6,597 | 30% | Rs 4.22 lakh, Rs 1.46 lakh |
| Yesterday's high breakout | -71.2% | 3,630 | 31% | Rs 3.56 lakh, Rs 1.00 lakh |

All three lose even before charges.
