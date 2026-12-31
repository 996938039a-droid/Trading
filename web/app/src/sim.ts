// What-if walk over published sample paths. Same exit order as the engine: gap, stop, target, time.
export type Path = number[][]; // days of [open, high, low, close] as ratios to the signal close
export type Side = { stt_pct: { buy: number; sell: number }; stamp_pct: { buy: number; sell: number } };
export type Costs = {
  delivery: Side & { brokerage_pct: number; depository_rs_per_sell: number };
  both: { exchange_pct: number; sebi_rs_per_crore: number; gst_pct: number };
};

export function charges(value: number, side: "buy" | "sell", c: Costs): number {
  const exchange = (value * c.both.exchange_pct) / 100;
  const sebi = (value * c.both.sebi_rs_per_crore) / 1e7;
  const brokerage = (value * c.delivery.brokerage_pct) / 100;
  return brokerage + exchange + sebi + (value * (c.delivery.stt_pct[side] + c.delivery.stamp_pct[side])) / 100 +
    (side === "sell" ? c.delivery.depository_rs_per_sell : 0) + ((brokerage + exchange + sebi) * c.both.gst_pct) / 100;
}

export type Outcome = { pTarget: number; pStop: number; pTime: number; average: number; worst: number; results: number[] };

export function walk(paths: Path[], o: { close: number; stop: number; targetR: number; trail: number; qty: number;
                                          sessions: number; slip: number; shock: number; costs: Costs }): Outcome {
  const results: number[] = [];
  let target = 0, stopped = 0, timed = 0;
  for (const path of paths) {
    const factor = 1 - o.shock / 100; // a sudden market fall on the first morning
    const days = path.slice(0, o.sessions).map((d) => d.map((v) => v * o.close * factor));
    const entry = days[0][0] * (1 + o.slip);
    if (!(days[0][0] > o.stop && entry > o.stop)) continue; // the order would be cancelled
    const goal = entry + o.targetR * (entry - o.stop);
    let stop = o.stop, high = entry, exit = 0, why = "";
    for (let i = 0; i < days.length && !why; i++) {
      const [open, top, low, close] = days[i];
      if (i && open <= stop) [exit, why] = [open, "stop"];
      else if (low <= stop) [exit, why] = [stop, "stop"];
      else if (i && open >= goal) [exit, why] = [open, "target"];
      else if (top >= goal) [exit, why] = [goal, "target"];
      else if (i === days.length - 1) [exit, why] = [close, "time"];
      high = Math.max(high, close);
      if (o.trail) stop = Math.max(stop, high - o.trail);
    }
    const bought = o.qty * entry, sold = o.qty * exit * (1 - o.slip);
    results.push(sold - bought - charges(bought, "buy", o.costs) - charges(sold, "sell", o.costs));
    if (why === "target") target++;
    else if (why === "stop") stopped++;
    else timed++;
  }
  const n = results.length || 1;
  const sorted = [...results].sort((a, b) => a - b);
  const tail = sorted.slice(0, Math.max(1, Math.floor(sorted.length / 20)));
  return { pTarget: target / n, pStop: stopped / n, pTime: timed / n, results,
    average: results.reduce((a, b) => a + b, 0) / n, worst: tail.reduce((a, b) => a + b, 0) / (tail.length || 1) };
}
