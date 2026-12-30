# Worked examples

Every formula with made-up inputs and the expected answer. The engine's tests must match these.
This file is written by `tools/worked_examples.py`, so change the script and not this page.

## Indicators

| Example | Rule | Inputs | Expected |
| --- | --- | --- | --- |
| Simple average, 20 days | Mean of the last 20 closes | close[i] = 100 + 0.5i + [0, 1.2, -0.8, 0.6, -1.5][i mod 5], for i = 0..44 | **117.15** |
| EMA, 20 days | k = 2/21, seeded with the first 20-day simple average | close[i] = 100 + 0.5i + [0, 1.2, -0.8, 0.6, -1.5][i mod 5], for i = 0..44 | **117.0812** |
| RSI(14) | Wilder smoothing | close[i] = 100 + 0.5i + [0, 1.2, -0.8, 0.6, -1.5][i mod 5], for i = 0..44 | **61.4467** |
| MACD(12, 26, 9) | EMA12 - EMA26, its 9-day EMA, and the difference | close[i] = 100 + 0.5i + [0, 1.2, -0.8, 0.6, -1.5][i mod 5], for i = 0..44 | macd **3.418**; signal **3.4786**; histogram **-0.0606** |
| ATR(14) | Wilder average of the true range | close[i] = 100 + 0.5i + [0, 1.2, -0.8, 0.6, -1.5][i mod 5], for i = 0..44; high = close + 1.5; low = close - 1.25 | **3.123** |
| ADX(14) | Wilder directional movement | close[i] = 100 + 0.5i + [0, 1.2, -0.8, 0.6, -1.5][i mod 5], for i = 0..44; high = close + 1.5; low = close - 1.25 | adx **28.4188**; plus di **34.0459**; minus di **21.3613** |
| VWAP | Sum of price x volume / sum of volume, from the day's open | (price, volume): [(101, 200), (102, 300), (100, 500)] | **100.8** |
| Relative volume | Today's volume / mean of the previous 20 days | today 1,800,000; 20-day mean 1,200,000 | **1.5** |

## Scoring

| Example | Rule | Inputs | Expected |
| --- | --- | --- | --- |
| Percentile P(x) | 100 x (values below x + half the ties) / count, over the previous 252 sessions, today excluded | previous 252 values are 1, 2, ..., 252; today = 190 | **75.1984** |
| Inverted percentile | 100 - P(x) | same as above | **24.8016** |

## Layers

| Example | Rule | Inputs | Expected |
| --- | --- | --- | --- |
| Global | Mean of nine parts, equal weight: P of four index returns, then inverted P of US VIX, US 10-year, dollar index, USD/INR, Brent | P: 70, 60, 55, 65 and 40, 60, 45, 70, 50 (these five are inverted) | **53.8889** |
| India macro | Improving 70, unchanged 50, worsening 30; mean of five; then sector adjustment of up to 10 either way | inflation improving, repo unchanged, IIP worsening, PMI improving, GST improving; sector +10 | **68.0** |
| Flows | 0.4 P(FII 5d) + 0.2 P(FII 20d) + 0.2 P(DII 5d) + 0.2 P(FII index futures long share) | 80, 60, 50, 40 | **62.0** |
| Flows with a missing part | Drop the part and rescale the rest of the layer | 80, 60, 50, missing | **67.5**. Proposed rule, see DECISIONS.md |
| Breadth | Mean of % above 50-day, % above 200-day, P(10-day advance/decline), P(new highs - new lows) | 58, 62, 70, 66 | **64.0** |
| Derivatives | Price and open interest: up/up 80, up/down 65, down/down 35, down/up 20 | price +1.2%, open interest -3% | **65** |
| Sector strength | 0.3 x 1-month + 0.4 x 3-month + 0.3 x 6-month return, each minus Nifty; then percentile among sectors | sector 4%, 10%, 12%; Nifty 2%, 5%, 9%; strength is above 15 of the 19 other sectors | strength **3.5**; score **78.9474** |
| Chart | Sum of points | above 20 EMA, 50-day and 200-day; 50 above 200; 3-month strength percentile 75; RSI 62; MACD histogram positive; ADX 22 | **85.0** |
| Volume | 40 x min(relative volume / 2, 1) + 0.3 x P(delivery %) + 30 x up-day share | relative volume 1.5; P(delivery) 70; up-day share 0.6 | **69.0** |
| Volume without delivery data | Drop the delivery part and rescale by 100/70 | relative volume 1.5; up-day share 0.6 | **68.5714**. Proposed rule, see DECISIONS.md |
| Fundamentals | Points x sector percentile / 100 | ROCE 80, sales growth 60, profit growth 70, low debt 90, cash flow/profit 50, cheapness 40 | **64.5** |
| Fundamentals (banks) | Points x sector percentile / 100 | return on assets 80, low bad loans 70, capital 60, loan growth 50, low price/book 40 | **62.0** |
| Ownership | Start 50, then add or subtract | pledge 3%; promoter holding up; institutions down; insider buying | **45** |
| News | 50 + 10 x sum(tone x importance x 0.5^(sessions / 2)), limited to 0-100 | tone +2, importance 2, 2 sessions old; tone -1, importance 1, today | **60.0** |

## Totals

| Example | Rule | Inputs | Expected |
| --- | --- | --- | --- |
| Swing total | Weighted mean of layer scores | global: 51.7, macro: 68, flows: 62, breadth: 64, derivatives: 65, sector: 78.9, chart: 85, volume: 69, fundamentals: 64.5, ownership: 45, news: 60 | **69.426** |
| Swing total, stock without futures | Drop the layer and rescale (5% missing, so allowed) | same, derivatives missing | **69.6589** |
| Too much missing | No signal if over 20% of weight is missing | swing with chart and derivatives missing | missing weight **25**; signal **no** |

## Regime

| Example | Rule | Inputs | Expected |
| --- | --- | --- | --- |
| Panic comes first | VIX above its 90th percentile, or Nifty down over 5% in 5 sessions | VIX percentile 93; Nifty above its 200-day average | **panic** |
| Up | Nifty > 200-day, 50-day > 200-day, breadth over 55% | VIX percentile 40; Nifty 5-day +1%; both true; breadth 61% | **up** |
| Down | Nifty < 200-day and breadth under 40% | VIX percentile 70; Nifty 5-day -2%; below; breadth 34% | **down** |
| Sideways | Anything else | VIX percentile 50; Nifty above 200-day; breadth 48% | **sideways** |

## Risk

| Example | Rule | Inputs | Expected |
| --- | --- | --- | --- |
| Swing size | floor(account x risk / (entry - stop)), capped at 10% of account | account 500,000; risk 1%; entry 420; ATR 9, so stop 402 | by risk **277**; by 10pct cap **119**; quantity **119**; loss at stop **2,142**; actual risk pct **0.428**. The 10% cap decides the size, not the 1% risk |
| Swing size, wide stop | Same | entry 420; stop 370 | by risk **100**; by 10pct cap **119**; quantity **100**; loss at stop **5,000**; actual risk pct **1.0** |
| Intraday size | Same | account 500,000; risk 0.25%; entry 420; stop 415 | by risk **250**; by 10pct cap **119**; quantity **119**; loss at stop **595**; actual risk pct **0.119**. The cap decides here too |
| Swing size in a down market | Risk is halved | risk 0.5%; entry 420; stop 370 | by risk **50**; by 10pct cap **119**; quantity **50**; loss at stop **2,500**; actual risk pct **0.5** |
| Target | Swing: entry + 2 x risk. Intraday: entry + 1.5 x risk | swing 420 / 402; intraday 420 / 415 | swing **456**; intraday **427.5** |
| Drawdown halt | Fall from the highest value so far; swing halts at 10% | values 500,000; 530,000; 476,000 | drawdown pct **10.19**; halt **yes** |

## Costs

| Example | Rule | Inputs | Expected |
| --- | --- | --- | --- |
| Delivery buy | Zerodha rates in RESEARCH.md | 119 shares at 420 | brokerage **0**; stt **49.98**; exchange **1.53**; sebi **0.05**; stamp **7.5**; depository **0**; gst **0.29**; total **59.35**. Before contract-note rounding; STT and stamp duty are rounded to the rupee on a real note |
| Delivery sell | Same, plus the depository charge | 119 shares at 456 | brokerage **0**; stt **54.26**; exchange **1.67**; sebi **0.05**; stamp **0**; depository **15.34**; gst **0.31**; total **71.63** |
| Intraday round trip | Same | 119 shares, buy 420, sell 427.5 | **53.69** |

## Simulator

| Example | Rule | Inputs | Expected |
| --- | --- | --- | --- |
| Expected value | Sum of probability x result after costs | target 38% = 4153.02; stop 50% = -2266.32; time exit 12% = 200 | **468.99** |
| Break-even hit rate | loss / (win + loss), after costs | same win and loss | **0.353** |
| Average of the worst 5% | Mean of the worst 5% of results | 100 results whose worst five are [-4000, -3000, -2500, -2300, -2200] | **-2,800.0** |
| Gap through the stop | Fill at the gap price, not the stop | stop 402; next open 391; 119 shares bought at 420 | **-3,451**. Before costs |

## Reporting

| Example | Rule | Inputs | Expected |
| --- | --- | --- | --- |
| Calibration gap | Predicted hit rate minus actual hit rate | 50 trades predicted at 40% on average; 17 hit | predicted **40**; actual **34**; gap points **6** |
| Ledger check | Cash + holdings at cost = starting cash - charges + realised profit | start 500,000; buy 119 at 420; charges 59.35 | cash **449,960.65**; holdings at cost **49,980**; sum **499,940.65** |

## Chart patterns

| Example | Rule | Inputs | Expected |
| --- | --- | --- | --- |
| Pivot high | High not beaten by 5 bars either side; known only after those 5 bars | high 110 at bar 20; bars 15-25 otherwise peak at 108 | **pivot at bar 20, usable from bar 25** |
| Support or resistance | 2 or more pivots within 0.5 ATR | ATR 4; pivot highs 110 and 111.5 | **resistance at 110.75** |
| Breakout | Close beyond the level by 0.25 ATR on 1.5x volume | level 110.75; ATR 4; close 112; volume 1.6x | **yes (needs 111.75)** |
| Double bottom | Lows within 3%, 10-60 bars apart, 5% swing between, close above the middle | lows 100 and 102, 25 bars apart; middle high 108; close 109 | **yes** |
| Head and shoulders | Head 3% beyond shoulders that are within 3%; close through the neckline | shoulders 110 and 111; head 116; neckline 102; close 101 | **yes, a warning** |
| Cup and handle | 12-35% deep, 30-130 bars; handle 5-20 bars, retracing under a third | rim 120, low 96, 60 bars; handle low 114 over 8 bars | **yes (20% deep, retrace 25%)** |
| Flag | 10% move within 10 bars; then 5-15 bars retracing under 38% | 100 to 112 in 8 bars; then low 108 over 7 bars | **yes (retrace 33%)** |
| Engulfing candle | Body covers the previous opposite body, at support or resistance | previous 105 to 103; today 102.5 to 105.5, at support | **yes** |
