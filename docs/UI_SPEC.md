# Screen specification

Applies to either route in decision D3. Phone is 375 px wide, laptop 1440 px.

## Every screen

- Starts with one plain sentence saying what it means today, then a picture.
- Shows when the data was last updated. Old data turns the line amber and says so in words.
- Colour never stands alone: gain and loss also carry a plus or minus sign, statuses a word.
- Any underlined term opens its glossary entry.
- Text is at least 16 px on phones, and buttons at least 44 px high.
- **Phone:** one column; bottom bar with Today, Desks, Portfolio, Journal and More.
- **Laptop:** left menu with all ten screens; content up to 1,240 px wide.
- **Empty:** says why, for example "No stock passed today. 412 failed the trend rule."
- **Blocked:** says which data failed the health check, and hides new signals.

## Screens

| Screen | First sentence, example | Phone, top to bottom | Laptop | Actions |
| --- | --- | --- | --- | --- |
| Today | "Markets are rising, and 3 swing ideas passed." | Mood dial with its inputs; desk cards; open positions near a stop; events; world heat map; fund flow bars; sector quadrant | Dial and desk cards on the first row; heat map, flows and sectors in three columns | Open a stock |
| Macro and news | "Inflation fell; no policy meeting this week." | Next five events; small trend chart per indicator; news list with tone and importance in words | Indicators left, news timeline right | Filter by stock or tone; open source |
| Desks | "Swing has 3 ideas; intraday is paused." | Tabs for the three desks; a card per idea with entry, stop, target, quantity, rupees at risk and probability; "Why not" list below | Table left, chosen idea right | Open a stock; search rejected stocks |
| Stock detail | "Passed: strong trend on high volume." | Candle chart with entry, stop, target and volume; reasons for; reasons against; cancel condition; score by layer; news pins | Chart takes two thirds; plan and reasons the rest; scores below | Change period; show patterns; take or skip |
| Scenario lab | "About 38 in 100 paths hit the target first." | Fan of paths; bars for target, stop and time exit; result spread; sliders for stop, size and shock; crash replays shown separately as losses | Sliders left, pictures right | Move sliders; reset |
| Portfolio | "Up 2.1% since the start; Nifty is up 1.4%." | Value against Nifty; fall from peak; holdings; sector share against the 25% limit | Two charts side by side; holdings table; correlation heat map | Switch desk |
| Journal | "2 decisions need a note." | Notes to write; past entries including skipped ideas | List left, entry right | Write and save a note |
| Performance | "Too few trades to judge: 14 of 100." | Predicted against actual; results by desk; profit and loss spread; results by pattern | Two columns | Choose desk and dates |
| Data health | "All sources are fresh except fund flows." | A row per source: status word, last update, source, what it blocks | Same, as a table | None |
| Settings | "New signals are on." | Pause state; limits, read only; config version; glossary; data notices | Same, two columns | Pause (see D3) |

## Limits on what is claimed

- Under 100 closed trades on a desk, probabilities are labelled "not yet proven".
- Crash replays show losses, never a probability.
- The long-term desk shows a range of outcomes, never a target probability.
- Every idea is marked "fake money".
- If a check had no data, such as the surveillance list, the idea says so.
