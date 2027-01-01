// What each pattern name means, in plain words. "side" is how traders usually read it, not a promise.
type Info = { side: "up" | "down" | "neutral"; is: string; means: string; care: string };
const p = (side: Info["side"], is: string, means: string, care: string): Info => ({ side, is, means, care });

export const RECORD = "This system has not tested this pattern on its own. Buying at chart levels as a whole lost money on past prices.";

const BREAK = "Wait for the price to close through the line. Many attempts turn back, especially with low volume.";
const ONE = "A single candle is weak evidence. Wait for the next candle to move the same way.";
const FEW = "Wait for the next candle to confirm, and check where the price is: it means little in the middle of a sideways stretch.";

export const PATTERNS: Record<string, Info> = {
  "double bottom": p("up", "Two lows at about the same price with a peak between them (a W shape).", "Sellers failed twice at one level. A rise above the middle peak suggests a turn upwards.", BREAK),
  "double top": p("down", "Two highs at about the same price with a dip between them (an M shape).", "Buyers failed twice at one level. A fall below the middle dip suggests a turn downwards.", BREAK),
  "triple bottom": p("up", "Three lows at about the same price.", "A floor that has held three times. A rise above the peaks between suggests a turn upwards.", BREAK),
  "triple top": p("down", "Three highs at about the same price.", "A ceiling that has held three times. A fall below the dips between suggests a turn downwards.", BREAK),
  "inverse head and shoulders": p("up", "Three lows, the middle one deepest.", "A fall that is losing strength. A rise above the neckline suggests a turn upwards.", BREAK),
  "head and shoulders": p("down", "Three highs, the middle one tallest.", "A rise that is losing strength. A fall below the neckline suggests a turn downwards.", BREAK),
  "ascending triangle": p("up", "A flat ceiling with rising lows under it.", "Buyers are paying more each time. It often breaks upwards.", BREAK),
  "descending triangle": p("down", "A flat floor with falling highs above it.", "Sellers are accepting less each time. It often breaks downwards.", BREAK),
  "symmetrical triangle": p("neutral", "Highs falling and lows rising, squeezing together.", "The market is undecided. The side it breaks out of shows the likelier direction; here the upward level is shown.", "It can break either way, and false starts are common."),
  "falling wedge": p("up", "Highs and lows both falling, with the range narrowing.", "The fall is slowing. A rise above the last high suggests a turn upwards.", BREAK),
  "rising wedge": p("down", "Highs and lows both rising, with the range narrowing.", "The rise is slowing. A fall below the last low suggests a turn downwards.", BREAK),
  "rectangle (range)": p("neutral", "The price moving between a flat floor and a flat ceiling.", "No direction yet. A close above the ceiling is read as positive, below the floor as negative.", BREAK),
  "bull flag": p("up", "A sharp rise, then a short gentle dip.", "A pause in a strong rise, which often continues above the top of the flag.", "If the dip gives back more than half the rise, it is no longer a flag."),
  "bear flag": p("down", "A sharp fall, then a short gentle bounce.", "A pause in a strong fall, which often continues below the bottom of the flag.", BREAK),
  "bull pennant": p("up", "A sharp rise, then a small squeezing triangle.", "A short rest in a strong rise, which often continues.", BREAK),
  "bear pennant": p("down", "A sharp fall, then a small squeezing triangle.", "A short rest in a strong fall, which often continues.", BREAK),
  "cup and handle": p("up", "A rounded dip back to the old high, then a small second dip.", "A long base. A rise above the rim suggests the earlier climb resumes.", "It takes weeks to form and is easy to see where it is not."),
  "inverted cup and handle": p("down", "A rounded rise and fall back to the old low, then a small bounce.", "A slow turn downwards if the price falls below the rim.", BREAK),
  "double-bottom neckline": p("up", "Intraday: two lows at nearly one price, with the peak between them as the entry.", "A rise above that peak suggests buyers have taken over for now.", "Five minute patterns are noisy, and charges matter more on short trades."),
  "pullback (flag) high": p("up", "Intraday: the high from which the price dipped after a strong start.", "A rise back above it suggests the morning's move continues.", "Five minute patterns fail often."),
  "first 15 minutes' high": p("up", "The highest price of the first 15 minutes of the day.", "Trading above it is read as strength for the day.", "Early moves often reverse."),
  "yesterday's high": p("up", "The highest price of the previous day.", "Trading above it is read as buyers being willing to pay more than yesterday.", "Price often touches it and falls back."),
  doji: p("neutral", "Opening and closing price almost the same.", "Buyers and sellers are evenly matched. After a long move it can mark hesitation.", ONE),
  hammer: p("up", "A small body at the top with a long tail below, after a fall.", "Sellers pushed it down but buyers brought it back.", ONE),
  "hanging man": p("down", "The same shape as a hammer, but after a rise.", "Selling appeared during the day even though it recovered. A warning.", ONE),
  "inverted hammer": p("up", "A small body at the bottom with a long tail above, after a fall.", "Buyers tried to push up. A possible early turn.", ONE),
  "shooting star": p("down", "A small body at the bottom with a long tail above, after a rise.", "Buyers pushed it up and were beaten back.", ONE),
  "bullish marubozu": p("up", "A long rising candle with hardly any tails.", "Buyers were in control from open to close.", "After a big jump the next candles often give some back."),
  "bearish marubozu": p("down", "A long falling candle with hardly any tails.", "Sellers were in control from open to close.", ONE),
  "bullish engulfing": p("up", "A rising candle that covers the whole body of the falling one before it, after a fall.", "Buying has overtaken selling.", FEW),
  "bearish engulfing": p("down", "A falling candle that covers the whole body of the rising one before it, after a rise.", "Selling has overtaken buying.", FEW),
  "bullish harami": p("up", "A small rising candle inside the body of a long falling one.", "The fall may be losing force.", FEW),
  "bearish harami": p("down", "A small falling candle inside the body of a long rising one.", "The rise may be losing force.", FEW),
  "piercing line": p("up", "After a long fall candle, one that opens lower and closes above its middle.", "Buyers answered strongly.", FEW),
  "dark cloud cover": p("down", "After a long rising candle, one that opens higher and closes below its middle.", "Sellers answered strongly.", FEW),
  "morning star": p("up", "A long fall, a small candle, then a strong rise.", "A three candle turn upwards.", FEW),
  "evening star": p("down", "A long rise, a small candle, then a strong fall.", "A three candle turn downwards.", FEW),
  "three white soldiers": p("up", "Three strong rising candles in a row.", "Steady buying.", "After three big days the price may be stretched; buying late is risky."),
  "three black crows": p("down", "Three strong falling candles in a row.", "Steady selling.", FEW),
};
