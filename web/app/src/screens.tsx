import { useEffect, useMemo, useState } from "react";
import { addNote, fakeOrder, fakeOrders, isPaused, journal, setPaused, uploadedReports, uploadReport, plans, savePlan, turnOnNotifications, type Note, type Plan, type Live, doc } from "./data.ts";
import { Talk } from "./chat.tsx";
import { Bars, Candles, Dial, Donut, Fan, gain, Heat, Histogram, Lines, Quadrant, Radar, rupees, signed, Spark, type Level, type Shape } from "./charts.tsx";
import { walk } from "./sim.ts";
import { GLOSSARY } from "./glossary.ts";
import { PATTERNS, RECORD } from "./patterns.ts";
import { Card, Page, Term, Updated, useLoad , useLive } from "./ui.tsx";

type Any = any; // published documents are checked by the engine's tests
const DESKS: Record<string, string> = { mine: "My fake trades", current: "Swing (chart levels)", envelope: "Swing (envelope skip)", patient: "Swing (patient rules)", model: "Machine learning model", speedup: "Speeding up (your strategy)" };
const price = (v: number) => v.toLocaleString("en-IN", { maximumFractionDigits: 2 });
const stockLink = (s: string) => <a href={`#stock/${encodeURIComponent(s)}`}>{s}</a>;

const tone = (v: number) => (v > 0 ? "up" : v < 0 ? "down" : "");

/** What your own fake account has made: in rupees and percent, with today's part. */
function Earnings() {
  const { live, fresh } = useLive();
  const { data: book } = useLoad<Any>(() => doc("portfolio"), "portfolio");
  const desk = book?.desks.find((d: Any) => d.desk === "mine");
  if (!desk && !live) return null;
  const value = live?.mine.value ?? desk.value, start = desk?.start ?? 500000;
  const holdings: Any[] = live?.mine.holdings ?? desk.holdings;
  const total = value - start;
  const open = holdings.reduce((a, h) => a + h.pnl, 0);
  const today = live ? holdings.reduce((a, h) => {
    const q = live.prices[h.symbol];
    const from = h.day === live.date ? h.entry : q?.prev;
    return q && from ? a + h.qty * (q.last - from) : a;
  }, 0) : null;
  const invested = holdings.reduce((a, h) => a + h.qty * h.entry, 0);
  const charges: number | undefined = live?.mine.charges ?? desk?.charges;
  const figure = (name: string, value: string, mood = "", small?: string) => <div><span>{name}</span><b className={mood}>{value}</b>{small && <small>{small}</small>}</div>;
  return (
    <section className="kpis">
      <p className="label">Your fake money{live ? (fresh ? " · live" : ` · as of ${live.as_of.slice(11, 16)}`) : ""}</p>
      <div>
        {figure(charges == null ? "Total result" : "Result after charges", gain(total), tone(total), signed((100 * total) / start, "%", 2))}
        {figure("Account value", rupees(value), "", `started with ${rupees(start)}`)}
        {figure("Today", today == null ? "–" : gain(today), today == null ? "" : tone(today), today == null ? "no live price" : undefined)}
        {figure("Open trades", gain(open), tone(open), invested ? signed((100 * open) / invested, "%", 2) : `${holdings.length} held`)}
        {figure("Closed trades", gain(total - open + (charges ?? 0)), tone(total - open + (charges ?? 0)), charges == null ? "with charges" : "before charges")}
        {charges != null && figure("Charges paid", gain(-charges), "", `before charges ${gain(total + charges)}`)}
      </div>
    </section>
  );
}

/** Approve a pick: it is fake bought by your computer when the price reaches the entry. */
const STOCK_PCT = 10, SECTOR_PCT = 25; // the limits in config/rules.yaml
/** What an order would do to the account's limits, in words. Empty means nothing to warn about. */
function useWarnings(symbol: string, cost: number): string[] {
  const account = useMine();
  const stocks = useIndustries();
  const [flags, setFlags] = useState<Record<string, string>>({});
  useEffect(() => { doc<Any>("symbols").then((d) => setFlags(d.flags ?? {}), () => {}); }, []);
  if (!cost) return [];
  // what this stock and its sector come to if this and your other waiting auto-buys all fill
  const waiting = account.requests.filter((r: Any) => r.side === "buy" && r.status === "waiting" && r.entry && r.symbol !== symbol);
  const sector = stocks[symbol]?.sector;
  const inSector = sector ? [...account.holdings.map((h: Any) => [h.symbol, h.qty * h.last]), ...waiting.map((r: Any) => [r.symbol, r.qty * r.entry])]
    .reduce((sum, [x, v]) => sum + (stocks[x as string]?.sector === sector ? (v as number) : 0), cost) : 0;
  const queued = waiting.reduce((sum: number, r: Any) => sum + r.qty * r.entry, 0);
  const stockPct = (100 * cost) / account.value, sectorPct = (100 * inSector) / account.value;
  const out: string[] = flags[symbol] ? [`Red flag on record: ${flags[symbol]}. The automatic accounts do not buy it; your own buy still goes through.`] : [];
  if (cost > account.cash) return [...out, `Not enough fake cash: you have ${rupees(account.cash)} free, so this would not be bought. Lower the number of shares.`];
  if (stockPct > STOCK_PCT + 0.05) out.push(`This puts ${stockPct.toFixed(0)}% of your account in one stock (guide: ${STOCK_PCT}%). It is still bought.`);
  if (sectorPct > SECTOR_PCT + 0.05) out.push(`This takes ${sector} to ${sectorPct.toFixed(0)}% of your account (guide: ${SECTOR_PCT}%). It is still bought.`);
  if (queued && cost + queued > account.cash) out.push("Your waiting auto-buys and this one need more than your free cash. Whichever fills last is not bought.");
  if (account.holdings.length + waiting.length >= 8) out.push("You already hold or wait on 8 stocks, the most the account takes. This is not bought unless a slot is free.");
  return out;
}

/** A small warning mark beside an order button: point at it, or tap it, to read why. */
function Warn({ items }: { items: string[] }) {
  const [open, set] = useState(false);
  if (!items.length) return null;
  return (
    <span className={`warn ${open ? "open" : ""}`}>
      <button type="button" aria-expanded={open} onClick={() => set(!open)} onBlur={() => set(false)}>⚠ {items.length === 1 ? "1 warning" : `${items.length} warnings`}</button>
      <span className="warntip" role="tooltip">{items.map((w) => <span key={w}>{w}</span>)}</span>
    </span>
  );
}

function AutoBuy({ symbol, entry, stop, target, now, intraday, qty, note }: { note?: string; symbol: string; entry: number; stop?: number; target?: number; now?: number; intraday?: boolean; qty?: number }) {
  const [said, say] = useState("");
  const [sent, setSent] = useState(false);
  const { cancel } = useCancels();
  const { live } = useLive();
  const price_ = live?.prices[symbol]?.last ?? now ?? entry;
  const [typed, setTyped] = useState<number>();
  const account = useMine();
  const shares = typed ?? Math.max(1, Math.min(qty || Infinity, Math.floor((account.value * STOCK_PCT) / 100 / entry)));
  const cost = shares * entry;
  const found = useWarnings(symbol, cost), warnings = note ? [note, ...found] : found; // a note joins the warnings, so the card keeps its shape
  const short = cost > account.cash; // the fake account cannot borrow
  const when = intraday || price_ < entry ? "above" : "below";
  const approve = () => {
    say("Sending…");
    fakeOrder({ symbol, side: "buy", qty: shares, entry: Math.round(entry * 100) / 100, trigger_when: when, valid_days: intraday ? 0 : 5, term: intraday ? "intraday" : "swing",
      ...(stop && target ? { stop: Math.round(stop * 100) / 100, target: Math.round(target * 100) / 100 } : {}) })
      .then(() => setSent(true)).then(() => say(`Approved. ${shares} shares are fake bought when the price ${when === "above" ? "rises" : "falls"} to ${price(entry)}${intraday ? " today, and sold by 3:10" : ", within 5 trading days"}. Nothing real is ordered.`), (e: Error) => say(e.message));
  };
  return (
    <>
      {sent ? <button onClick={() => { cancel(symbol); setSent(false); say("Cancelled. It will not be bought."); }}>Cancel this auto-buy</button>
        : <div className="auto write">
          <label><span className="k">Shares</span> <input type="number" min={1} value={shares} onChange={(e) => setTyped(Math.max(1, Math.floor(Number(e.target.value))))} /></label>
          <p className="cost"><span className="k">Invests about </span><b>{rupees(cost)}</b>{stop && stop < entry ? <span className="muted loss"><i> · </i>{rupees(shares * (entry - stop))} lost at the stop</span> : null}</p>
          <Warn items={warnings} />
          {!warnings.length && <p className="strip clear muted">No warnings</p>}
          <button className="approve" disabled={short || said === "Sending…"} onClick={approve}>Auto-buy<span className="more"> {shares} at {price(entry)}</span></button>
        </div>}
      {said && <p role="status" className="muted">{said}</p>}
    </>
  );
}

const stamp = (t?: string) => (t ? new Date(/[Z+]/.test(t.slice(10)) ? t : `${t.replace(" ", "T")}Z`).getTime() : 0);

/** Has a cancel been sent for this stock since the order was made? Read from what you sent, not only from what the computer has picked up. */
function useCancels() {
  const { data } = useLoad(fakeOrders, "fake-orders");
  const [sent, set] = useState<Record<string, number>>({});
  return {
    cancelled: (symbol: string, since?: string) => (!!sent[symbol] && sent[symbol] >= stamp(since))
      || !!data?.some((o) => o.symbol === symbol && o.side === "cancel" && stamp(o.created_at) >= stamp(since)),
    cancel: (symbol: string) => { set((x) => ({ ...x, [symbol]: Date.now() })); fakeOrder({ symbol, side: "cancel" }).catch(() => set((x) => ({ ...x, [symbol]: 0 }))); },
  };
}

/** Sell what your own account holds, at the live price. */
function SellButton({ symbol }: { symbol: string }) {
  const [said, say] = useState("");
  const asked = useMine().requests.some((r) => r.symbol === symbol && r.side === "sell" && r.status === "waiting");
  const sell = () => { say("Sending…"); fakeOrder({ symbol, side: "sell" }).then(() => say("Sell sent"), (e: Error) => say(e.message)); };
  return <button className="sell" disabled={!!said || asked} onClick={sell}>{asked ? "Selling…" : said || "Sell"}</button>;
}

/** An intraday buy is sold at 3:10 unless you keep it. Kept today, it can be switched back the same day. */
function KeepSwitch({ h }: { h: Any }) {
  const [said, say] = useState("");
  const [sent, setSent] = useState<boolean>(); // what `kept` was when you tapped
  const { live } = useLive();
  const { requests } = useMine();
  const mine = requests.filter((r: Any) => r.symbol === h.symbol && r.side === "update" && r.term);
  const waiting = mine.some((r: Any) => r.status === "waiting");
  const kept = h.term !== "Intraday" && h.day === live?.date && mine.some((r: Any) => r.status === "done" && r.term === "swing");
  if (h.term !== "Intraday" && !kept) return null;
  const pending = waiting || sent === kept;       // one tap is one request: wait for it to show
  const late = !!live && live.as_of.slice(11, 16) >= "15:10"; // switching back now sells straight away
  const send = () => { say(""); setSent(kept); fakeOrder({ symbol: h.symbol, side: "update", term: kept ? "intraday" : "swing" }).catch((e: Error) => { setSent(undefined); say(e.message); }); };
  return (
    <p className="keep write"><button type="button" disabled={pending} onClick={send}>{pending ? "Switching…" : kept ? (late ? "Sell it now after all" : "Sell at 3:10 after all") : "Keep overnight"}</button>
      <span className="muted">{said ? said : kept ? "Kept: sold only at your stop or target." : "Sells at 3:10 today unless you keep it."}</span></p>
  );
}

/** The bottom of an idea: its chart, then Sell if you hold it, Cancel if a buy is waiting, else approve. */
function Actions({ chart, ...pick }: { chart?: boolean; symbol: string; entry?: number; stop?: number; target?: number; now?: number; intraday?: boolean; qty?: number }) {
  const account = useMine();
  const { live } = useLive();
  const held = account.holdings.find((h) => h.symbol === pick.symbol);
  const waiting = account.requests.find((r) => r.symbol === pick.symbol && r.side === "buy" && r.status === "waiting");
  const last = live?.prices[pick.symbol]?.last ?? held?.last;
  const { cancelled, cancel } = useCancels();
  const off = !!waiting && cancelled(pick.symbol, waiting.created_at);
  return (
    <div className="actions">
      {held && !chart && <p>You hold {held.qty} bought at {price(held.entry)}{last ? <> · <b className={tone(last - held.entry)}>{gain(held.qty * (last - held.entry))}</b></> : null}</p>}
      {held && chart && <>
        <p className="fig left"><span className="k">You hold</span><b>{held.qty} shares</b></p>
        <p className="fig right"><span className="k">Bought at</span><b>{price(held.entry)}</b></p>
        <p className="strip">{last ? <>Result now <b className={tone(last - held.entry)}>{gain(held.qty * (last - held.entry))}</b></> : "No price yet"}</p>
      </>}
      {!held && chart && waiting && !off && <>
        <p className="fig left"><span className="k">Waiting to buy</span><b>{waiting.qty ?? "–"} shares</b></p>
        <p className="fig right"><span className="k">Invests about</span><b>{waiting.entry ? rupees((waiting.qty ?? 0) * waiting.entry) : "–"}</b></p>
        <p className="strip muted">{waiting.entry ? `Waits for ${price(waiting.entry)}` : "Waiting for the price"}</p>
      </>}
      {off && !chart && <p className="muted after" title="It will not be bought.">Cancelled</p>}
      {chart && <a className="button ghost" href={`#stock/${encodeURIComponent(pick.symbol)}`}>Chart and analysis</a>}
      {held ? <SellButton symbol={pick.symbol} />
        : waiting && !off ? <button onClick={() => cancel(pick.symbol)}>Cancel buy{!chart && waiting.qty ? ` of ${waiting.qty}` : ""}{!chart && waiting.entry ? ` at ${price(waiting.entry)} (about ${rupees((waiting.qty ?? 0) * waiting.entry)})` : ""}</button>
          : pick.entry ? <AutoBuy {...pick} entry={pick.entry} note={off && chart ? "You cancelled the earlier order. It will not be bought." : undefined} /> : null}
    </div>
  );
}

/** The price right now with its change today, or the last close outside market hours. */
function Now({ symbol, close }: { symbol: string; close?: number }) {
  const { live, fresh } = useLive();
  const q = live?.prices[symbol];
  const last = q?.last ?? close;
  if (last == null) return <p className="now muted">No price yet</p>;
  const change = q?.prev ? 100 * (q.last / q.prev - 1) : null;
  return (
    <p className="now"><b>₹{price(last)}</b>{change != null && <span className={tone(change)}>{signed(change, "%", 2)} today</span>}
      <span className="muted">{q ? (fresh ? "live" : `at ${live!.as_of.slice(11, 16)}`) : "last close"}</span></p>
  );
}

const TERM_NAMES: Record<string, string> = { intraday: "Intraday", swing: "Swing", long: "Long term" };
function TermTag({ term }: { term?: string | null }) {
  return term ? <span className={`tag term-${term.split(" ")[0].toLowerCase()}`}>{TERM_NAMES[term] ?? term}</span> : null;
}

/** Every stock with its industry and figures, read once and shared. */
let industryRead: Promise<Any> | undefined;
function useIndustries(): Record<string, Any> {
  const [stocks, set] = useState<Record<string, Any>>({});
  useEffect(() => {
    let on = true;
    industryRead ??= doc<Any>("industries").catch((e) => { industryRead = undefined; throw e; });
    industryRead.then((d) => on && set(d.stocks), () => {});
    return () => { on = false; };
  }, []);
  return stocks;
}

const middle = (values: (number | null)[]) => {
  const sorted = values.filter((v): v is number => v != null).sort((a, b) => a - b);
  return sorted.length ? sorted[Math.floor(sorted.length / 2)] : null;
};

/** The stock's industry and how it is doing: the middle stock's change, and how many are up. Opens the list. */
/** RSI, ATR and the rest from daily candles, each with what the number means. */
function Tech({ symbol }: { symbol: string }) {
  const found = useIndustries()[symbol], t = found?.tech;
  if (!t) return <p className="muted">Indicators are not available for this stock.</p>;
  const n = (v: number | null, digits = 0) => v == null ? "–" : v.toFixed(digits);
  const trend = t.sma50 == null || t.sma200 == null ? ["–", "not enough history"]
    : found.close > t.sma50 && found.close > t.sma200 ? ["Up", "above its 50 and 200-day averages"]
      : found.close < t.sma50 && found.close < t.sma200 ? ["Down", "below its 50 and 200-day averages"] : ["Mixed", "between its 50 and 200-day averages"];
  const cells = [
    ["RSI", n(t.rsi), t.rsi == null ? "not enough history" : t.rsi >= 70 ? "overbought: rose fast, may pause" : t.rsi <= 30 ? "oversold: fell fast, may bounce" : t.rsi >= 55 ? "buyers are ahead" : t.rsi <= 45 ? "sellers are ahead" : "balanced"],
    ["ATR", t.atr == null ? "–" : `₹${price(t.atr)}`, t.atr_pct == null ? "not enough history" : `usual daily swing, ${t.atr_pct.toFixed(1)}%: ${t.atr_pct < 2 ? "calm" : t.atr_pct <= 4 ? "normal" : "jumpy"}`],
    ["ADX", n(t.adx), t.adx == null ? "not enough history" : t.adx >= 25 ? "strong trend, either way" : t.adx < 20 ? "no clear trend" : "a trend may be forming"],
    ["MACD", t.macd == null ? "–" : t.macd > 0 ? "Positive" : "Negative", t.macd == null ? "not enough history" : t.macd > 0 ? "momentum is turning up" : "momentum is turning down"],
    ["Trend", trend[0], trend[1]],
    ["Volume", t.volume_times == null ? "–" : `${t.volume_times.toFixed(1)}×`, t.volume_times == null ? "not enough history" : t.volume_times >= 1.5 ? "heavy trading" : t.volume_times < 0.7 ? "quiet trading" : "usual trading"],
  ];
  return (
    <div className="tech">
      <p className="muted">Daily indicators at the {day(t.day)} close</p>
      <div>{cells.map(([name, value, meaning]) => <p key={name}><span>{name}</span><b>{value}</b><small>{meaning}</small></p>)}</div>
    </div>
  );
}

const day = (iso: string) => new Date(iso).toLocaleDateString("en-IN", { timeZone: "Asia/Kolkata", day: "numeric", month: "short" });
const clockTime = (iso: string) => new Date(iso).toLocaleTimeString("en-IN", { timeZone: "Asia/Kolkata", hour: "2-digit", minute: "2-digit", hour12: false });
/** A news item's date and India time. 23:59 stands for a page that gave only a date. */
const newsTime = (iso: string) => clockTime(iso) === "23:59" ? day(iso) : `${day(iso)}, ${clockTime(iso)}`;

function useWatch() {
  const [data, set] = useState<Any>();
  useEffect(() => {
    let on = true;
    const read = () => doc<Any>("watch").then((d) => on && set(d), () => {});
    read();
    const timer = setInterval(read, 60_000);
    return () => { on = false; clearInterval(timer); };
  }, []);
  return data;
}

/** When the free watcher last read the feeds, so you can see it is running. */
function LastChecked({ data }: { data: Any }) {
  const at = data?.checked ?? data?.as_of;
  if (!at) return null;
  const minutes = Math.round((Date.now() - new Date(at).getTime()) / 60_000);
  return <p className={`updated${minutes > 20 ? " old" : ""}`}>Feeds last checked {newsTime(at)} ({minutes < 1 ? "just now" : minutes < 120 ? `${minutes} min ago` : `${Math.round(minutes / 60)} hours ago`}).{minutes > 20 ? " The check pauses while your laptop is off or busy." : ""}</p>;
}

/** One headline in a scrolling list. */
function FeedItem({ head, url, title, note }: { head: React.ReactNode; url: string; title: string; note?: string }) {
  return (
    <div className="item">
      <p className="head">{head}</p>
      <a href={url} target="_blank" rel="noreferrer noopener" title={title}>{title}</a>
      {note && <p className="note" title={note}>{note}</p>}
    </div>
  );
}

function Industry({ symbol }: { symbol: string }) {
  const stocks = useIndustries();
  const { live } = useLive();
  const found = stocks[symbol];
  const name = found?.industry ?? found?.sector;
  if (!name) return null;
  const group = Object.entries(stocks).filter(([, v]) => (v.industry ?? v.sector) === name);
  const today = middle(group.map(([s, v]) => { const q = live?.prices[s]; return q?.prev ? 100 * (q.last / q.prev - 1) : v.d1; }));
  const month = middle(group.map(([, v]) => v.m1)), quarter = middle(group.map(([, v]) => v.m3));
  const up = group.filter(([, v]) => v.m1 > 0).length;
  const mood = month == null ? "" : month > 2 ? "doing well" : month < -2 ? "doing badly" : "flat";
  return (
    <a className="industry" href={`#industry/${encodeURIComponent(name)}`}>
      <span className="tag">{name}</span> <b className={tone(month ?? 0)}>{mood}</b>
      <span className="muted">{[["last day", today], ["1 month", month], ["3 months", quarter]].filter(([, v]) => v != null).map(([n, v]) => `${n} ${signed(v as number, "%")}`).join(" · ")} · {up} of {group.length} up in a month</span>
    </a>
  );
}

const COLUMNS: [string, string, (v: number) => string][] = [["close", "Price", price], ["d1", "Today", (v) => signed(v, "%")], ["m1", "1 month", (v) => signed(v, "%")],
  ["m3", "3 months", (v) => signed(v, "%")], ["y1", "1 year", (v) => signed(v, "%")], ["off_high", "From 52-week high", (v) => signed(v, "%")],
  ["traded_cr", "Traded a day, ₹ crore", (v) => v.toLocaleString("en-IN", { maximumFractionDigits: 0 })], ["score", "Score", (v) => v.toFixed(0)]];

export function IndustryList({ name }: { name?: string }) {
  const stocks = useIndustries();
  const { live } = useLive();
  const [by, setBy] = useState("m3");
  const all = Object.entries(stocks).map(([symbol, v]) => {
    const q = live?.prices[symbol];
    return { symbol, ...v, close: q?.last ?? v.close, d1: q?.prev ? 100 * (q.last / q.prev - 1) : v.d1 } as Any;
  });
  const rows = all.filter((r) => !name || r.industry === name || r.sector === name).sort((a, b) => (b[by] ?? -1e18) - (a[by] ?? -1e18));
  if (!all.length) return <p className="muted">Industry names are not loaded yet.</p>;
  if (!name) {
    const names = [...new Set(all.map((r) => r.industry ?? r.sector))].sort();
    return <><h1>Industries</h1><Card>{names.map((n) => <a className="row" key={n} href={`#industry/${encodeURIComponent(n)}`}><span>{n}</span><span className="muted">{all.filter((r) => (r.industry ?? r.sector) === n).length} stocks</span></a>)}</Card></>;
  }
  const up = rows.filter((r) => r.m3 > 0).length;
  const sector = rows[0]?.sector;
  return (
    <>
      <h1>{name}: {up} of {rows.length} stocks are up over 3 months.</h1>
      <p className="muted">{sector && sector !== name && <>Part of <a href={`#industry/${encodeURIComponent(sector)}`}>{sector}</a>. </>}<a href="#industry">All industries</a>. Among the most traded stocks only. Tap a column to sort.</p>
      <Card full><div className="scroll"><table className="holdings"><thead><tr><th>Stock</th>{COLUMNS.map(([key, title]) => <th key={key}><button className="sort" onClick={() => setBy(key)}>{title}{by === key ? " ▼" : ""}</button></th>)}</tr></thead>
        <tbody>{rows.map((r) => <tr key={r.symbol}><td>{stockLink(r.symbol)}</td>{COLUMNS.map(([key, title, show]) => <td key={key} data-label={title} className={["d1", "m1", "m3", "y1"].includes(key) ? tone(r[key] ?? 0) : ""}>{r[key] == null ? "none" : show(r[key])}</td>)}</tr>)}</tbody></table></div></Card>
      <div className="tabs phone-sort">{COLUMNS.map(([key, title]) => <button key={key} className={by === key ? "on" : ""} onClick={() => setBy(key)}>{title}</button>)}</div>
    </>
  );
}

/** Sectors on Today: the chart shows numbers, and the table beside it names them in the same order. */
function SectorCard({ rows }: { rows: Any[] }) {
  const ranked = [...rows].sort((a, b) => b.strength - a.strength).map((x, i) => ({ ...x, n: i + 1 }));
  return (
    <Card full title="Sectors">
      <div className="sectors">
        <Quadrant rows={ranked} />
        <table><thead><tr><th>Sector</th><th>Stocks</th><th>3 months</th><th>Momentum</th></tr></thead>
          <tbody>{ranked.map((x) => <tr key={x.name}><td><a href={`#industry/${encodeURIComponent(x.name)}`}><span className="dot">{x.n}</span>{x.name}</a></td><td>{x.stocks}</td><td className={tone(x.strength)}>{signed(x.strength, "%")}</td><td className={tone(x.momentum)}>{signed(x.momentum, "%")}</td></tr>)}</tbody></table>
      </div>
      <p className="muted">{rows.length ? "3 months: how the middle stock of the sector moved. Momentum: how that figure changed in the last month. Tap a sector to see its stocks." : "No sectors stored yet."}</p>
    </Card>
  );
}

const strength = (v: number) => (Math.abs(v) >= 0.6 ? "strong" : Math.abs(v) >= 0.4 ? "moderate" : "weak");

function PairRow({ p, quarters }: { p: Any; quarters: string[] }) {
  const industries = useIndustries();
  const where = (s: string) => industries[s]?.industry ?? industries[s]?.sector ?? "";
  return (
    <div className="pair">
      <div className="head"><span><b>{stockLink(p.a)}</b> and <b>{stockLink(p.b)}</b></span><span className="tag">{strength(p.typical)} {p.typical.toFixed(2)}</span></div>
      <p className="muted">{[...new Set([where(p.a), where(p.b)].filter(Boolean))].join(" and ")}</p>
      <div className="bars" role="img" aria-label={`Link in each of the last ${quarters.length} quarters`}>
        {p.quarters.map((v: number, i: number) => <span key={i} title={`${quarters[i]}: ${v}`}><i style={{ height: `${Math.min(100, Math.abs(v) * 100)}%` }} className={v < 0 ? "neg" : ""} /></span>)}
      </div>
      <p className="muted">Quarters ranged {p.low.toFixed(2)} to {p.high.toFixed(2)} · same direction on {p.same_days_pct}% of days</p>
    </div>
  );
}

/** Stocks that have moved together or against each other, refreshed each quarter. */
export function Pairs() {
  const [tab, set] = useState<"together" | "opposite">("together");
  const [find, setFind] = useState("");
  return <Page<Any> name="pairs">{(d) => {
    if (!d.stocks) return <><h1>Pairs</h1><p className="muted">Not enough price history yet for eight full quarters.</p></>;
    const mine = d.by_stock[find];
    const held = d.held_up[tab];
    const list = d[tab].filter((p: Any) => !find || mine || p.a.includes(find) || p.b.includes(find));
    return (
      <>
        <h1>Stocks that move {tab === "together" ? "together" : "against each other"}</h1>
        <p className="muted">{d.stocks} most traded stocks, daily prices from {d.from} to {d.to}. Updated after each quarter ends.</p>
        <div className="tabs">{([["together", "Together"], ["opposite", "Opposite"]] as const).map(([k, n]) => <button key={k} className={tab === k ? "on" : ""} onClick={() => set(k)}>{n}</button>)}</div>
        <div className="grid">
          <Card full title="How to read this">
            <p>A link of 1 means two stocks always move in step, 0 means no link, and -1 means always opposite. {tab === "opposite" && "Here the part that follows the Nifty is taken out first: the number shows which does better on days the other does worse than the market."}</p>
            <p className={tab === "opposite" ? "notice" : "muted"}>{tab === "opposite"
              ? `${d.always_opposite_raw === 0 ? "No two stocks moved in opposite directions in every quarter" : `Only ${d.always_opposite_raw} pairs moved opposite in every quarter`} on raw prices, and even after taking out the market the opposite links are ${strength(held.before)}. Do not count on one stock rising because the other falls.`
              : "Moving together does not mean one leads the other. Holding two of a linked pair is close to holding twice as much of one."}</p>
            <p className="muted">Check: the top 50 pairs chosen on the first 7 quarters averaged {held.before.toFixed(2)}; in the 8th quarter they averaged {held.after.toFixed(2)}.</p>
          </Card>
          <Card full title="Look up one stock">
            <input placeholder="Stock symbol, such as INFY" value={find} onChange={(e) => setFind(e.target.value.toUpperCase())} />
            {mine && <div className="rows">{(tab === "together" ? mine.with : mine.against).map(([s, v]: [string, number]) => <div className="row" key={s}><span>{stockLink(s)}</span><span>{strength(v)} {v.toFixed(2)}</span></div>)}</div>}
            {find && !mine && <p className="muted">Type the full symbol. Stocks without two years of prices are not included.</p>}
          </Card>
          {!mine && <Card full title={tab === "together" ? "Most linked pairs" : "Most opposite pairs"}><div className="pairs">{list.map((p: Any) => <PairRow key={p.a + p.b} p={p} quarters={d.quarters} />)}</div></Card>}
        </div>
      </>
    );
  }}</Page>;
}

export function Today() {
  return <Page<Any> name="today">{(t) => (
    <>
      <Earnings />
      <h1>{t.headline}</h1>
      <Updated at={t.as_of} />
      <p className="notice">Practice only: these swing rules lost money when tested on 2011 to 2026. <a href="#performance">See the test.</a></p>
      {t.paused && <p className="notice">New signals are paused (kill switch).</p>}
      <div className="split news-side">
        <div className="col fill"><MarketEvents /></div>
        <div className="col">
          <Card title={<Term word="market mood">Market mood</Term>}>
            <Dial mood={t.mood} />
            <ul className="facts">
              <li>Nifty {t.inputs.nifty?.toLocaleString("en-IN")}, 5 days {signed(t.inputs.nifty_change_5d, "%")}</li>
              <li><Term word="breadth">Breadth</Term>: {t.inputs.breadth_above_200?.toFixed(0)}% above 200-day</li>
              <li><Term word="India VIX" />: higher than {t.inputs.vix_percentile?.toFixed(0)}% of past readings</li>
            </ul>
          </Card>
          <Card title="Coming up">
            {t.near_stop.map((h: Any) => <p key={h.symbol}>⚠ {stockLink(h.symbol)} is near its stop.</p>)}
            {t.events.length ? <div className="pairlist">{t.events.map((e: Any, i: number) => <p key={i}><span className="muted">{day(e.date)}</span><span>{stockLink(e.symbol)} {e.type.replaceAll("_", " ")}</span></p>)}</div> : <p className="muted">No events found.</p>}
          </Card>
        </div>
      </div>
      <Card full title="Fake money accounts">
        <div className="tile-grid">{t.desks.map((d: Any) => (
          <a className="account" href="#portfolio" key={d.desk}>
            <span className="name"><b>{DESKS[d.desk] ?? d.desk}</b><span className="muted">{d.holdings} held, {d.waiting} waiting{d.halted ? ", HALTED" : ""}</span></span>
            <span className="worth"><b>{rupees(d.value)}</b><span className={tone(d.value - d.start)}>{signed(100 * (d.value / d.start - 1), "%", 2)}</span></span>
            {d.charges != null && <span className="split-charges">
              <span><small>Before charges</small>{gain(d.value - d.start + d.charges)}</span>
              <span><small>Charges</small>{gain(-d.charges)}</span>
              <span><small>After charges</small>{gain(d.value - d.start)}</span>
            </span>}
          </a>
        ))}</div>
      </Card>
      <Card full title="World markets, last 5 days">
        <div className="tiles">{t.world.map((w: Any) => (
          <div key={w.name} className="tile" style={{ background: `color-mix(in srgb, ${w.change_5d < 0 ? "var(--red)" : "var(--blue)"} ${Math.min(45, Math.abs(w.change_5d ?? 0) * 12)}%, transparent)` }}>
            <span>{WORLD[w.name] ?? w.name.replaceAll("_", " ")}</span><b>{signed(w.change_5d, "%")}</b>
          </div>))}</div>
      </Card>
      <div className="stackpage">
        <SectorCard rows={t.sectors} />
        <Card full title="Big investors' net buying (₹ crore)"><Flows rows={t.flows} /></Card>
      </div>
    </>
  )}</Page>;
}

const WORLD: Record<string, string> = { brent: "Brent oil", dollar_index: "Dollar index", hang_seng: "Hang Seng", nasdaq: "Nasdaq", nikkei: "Nikkei", sp500: "S&P 500", us_10y_yield: "US 10-year yield", us_vix: "US VIX (fear)", usd_inr: "Rupees per dollar" };
const RELEASES: Record<string, string> = { inflation: "Inflation (CPI), %", repo_rate: "Repo rate, %", iip: "Factory output growth, %", pmi: "Manufacturing PMI", gst: "GST collection growth, %" };

/** Foreign (FII) and Indian (DII) institutions, side by side for each day. */
function Flows({ rows }: { rows: Any[] }) {
  if (!rows.length) return <p className="muted">No figures stored.</p>;
  const days = [...new Set(rows.map((f) => f.date as string))].slice(-10).reverse();
  const net = (date: string, who: string) => rows.find((f) => f.date === date && f.category === who)?.net as number | undefined;
  return (
    <>
      <table className="flows"><thead><tr><th>Day</th><th>Foreign (FII)</th><th>Indian (DII)</th><th>Together</th></tr></thead>
        <tbody>{days.map((d) => { const f = net(d, "FII"), i = net(d, "DII"); const cell = (v?: number) => v == null ? <td className="muted">–</td> : <td className={tone(v)}>{signed(v, "", 0)}</td>;
          return <tr key={d}><td>{day(d)}</td>{cell(f)}{cell(i)}{cell(f == null || i == null ? undefined : f + i)}</tr>; })}</tbody></table>
      <p className="muted">A plus means they bought more than they sold that day.</p>
    </>
  );
}

export function Macro() {
  return <Page<Any> name="macro">{(m) => {
    const groups: Record<string, Any[]> = {};
    m.releases.forEach((r: Any) => (groups[r.indicator] ??= []).push(r));
    return (
      <>
        <h1>{m.events.length ? `Next event: ${m.events[0].symbol} ${m.events[0].type.replaceAll("_", " ")} on ${m.events[0].date}.` : "No coming events are stored."}</h1>
        <div className="releases">
          {Object.entries(groups).map(([name, rows]) => (
            <Card key={name} title={RELEASES[name] ?? name.replaceAll("_", " ")}>
              <p className="big">{rows.at(-1).value}</p>
              <p className="muted">for {day(rows.at(-1).period)}</p>
              <p className="muted">{rows.length > 1 ? `Before: ${rows.slice(-4, -1).reverse().map((r) => `${r.value} (${day(r.period)})`).join(", ")}` : "No earlier figure stored"}</p>
            </Card>
          ))}
        </div>
        <div className="split even feeds">
          <div className="col"><MarketEvents /></div>
          <div className="col"><Watched /></div>
        </div>
        <Card full title="News from the morning run">
          {m.news.length ? <div className="feed two">{m.news.map((n: Any, i: number) => (
            <FeedItem key={i} url={n.url} title={n.title} head={<>{newsTime(n.date)} · {n.symbol === "MARKET" ? <b>Market</b> : stockLink(n.symbol)} · {n.tone > 0 ? "good" : n.tone < 0 ? "bad" : "neutral"}, {["", "minor", "notable", "major"][n.importance]}</>} />
          ))}</div> : <p className="muted">No news stored.</p>}
        </Card>
      </>
    );
  }}</Page>;
}

/** News on an idea card: the same size on every card. Longer text scrolls inside the box. */
function NewsBox({ news, against = [], unchecked = [] }: { news?: { points: number; reasons: string[] }; against?: string[]; unchecked?: string[] }) {
  const points = news?.points ?? 0;
  const bad = against.map((a) => (a.startsWith("news against it") ? "the news above" : a)); // the reasons are already listed
  return (
    <div className="newsbox" tabIndex={0} role="group" aria-label="News and checks">
      <span className={`tag ${points > 0 ? "up" : points < 0 ? "down" : ""}`}>news {news ? `${points > 0 ? "+" : ""}${points}` : "not counted"}</span>
      {news?.reasons.length ? news.reasons.map((r) => <p key={r}>{r}</p>) : <p>{news ? "No news is moving this stock." : "This list was made before news was counted."}</p>}
      {bad.length > 0 && <p><b>Against:</b> {bad.join("; ")}</p>}
      {unchecked.length > 0 && <p><b>Not checked:</b> {unchecked.join(", ")}</p>}
    </div>
  );
}

export function Desks() {
  const [tab, set] = useState("swing");
  const [find, setFind] = useState("");
  return (
    <>
      <div className="tabs">{[["swing", "Swing"], ["long", "Long term"], ["intraday", "Intraday"]].map(([k, n]) => <button key={k} className={tab === k ? "on" : ""} onClick={() => set(k)}>{n}</button>)}</div>
      <Page<Any> name="ideas">{(d) => tab === "swing" ? (
        <>
          <h1>{d.ideas.filter((i: Any) => i.status === "signal").length} swing idea(s) passed today. All fake money.</h1>
          <div className="ideas">{d.ideas.map((i: Any) => (
            <Card key={i.symbol} idea>
              <div><h2>{stockLink(i.symbol)} <span className="tag">{i.status === "signal" ? "passed" : "watch only"}</span></h2>
                <Industry symbol={i.symbol} />
                <Now symbol={i.symbol} close={i.spark?.at(-1)} /></div>
              <div><a href={`#stock/${encodeURIComponent(i.symbol)}`} aria-label={`Chart of ${i.symbol}`}><Spark values={i.spark ?? []} /></a>
              {i.levels?.pattern && <p>Pattern: <PatternName name={i.levels.pattern} /></p>}
              <p className="muted">{i.name} · <Term word="score" /> {i.score?.toFixed(0)}, {i.missing?.toFixed(0)}% missing</p></div>
              <div>{i.levels ? <dl><div><dt>Swing entry</dt><dd>{price(i.levels.entry)}</dd></div><div><dt><Term word="stop">Stop</Term></dt><dd>{price(i.levels.stop)}</dd></div><div><dt><Term word="target">Target</Term></dt><dd>{price(i.levels.target)}</dd></div></dl> : i.plan?.stop && <dl><div><dt>Last close</dt><dd>{price(i.plan.entry_about)}</dd></div><div><dt><Term word="stop">Stop</Term></dt><dd>{price(i.plan.stop)}</dd></div><div><dt><Term word="target">Target</Term></dt><dd>{price(i.plan.target)}</dd></div></dl>}
              {i.qty != null && !i.levels && <p>{i.qty} shares, {rupees(i.risk_rs)} at risk</p>}
              {i.p_target != null && <p>Simulated: target {(100 * i.p_target).toFixed(0)}%, stop {(100 * i.p_stop).toFixed(0)}%, average <span style={{ whiteSpace: "nowrap" }}>{gain(i.ev)}</span>. <b>{i.passes ? "Passes" : "Fails"}</b> the <Term word="probability">simulator</Term>.</p>}</div>
              <div><Tech symbol={i.symbol} /></div>
              <div><NewsBox news={i.news} against={i.against} unchecked={i.unchecked} /></div>
              <Actions chart symbol={i.symbol} qty={i.qty} entry={i.levels?.entry ?? i.plan?.entry_about} stop={i.levels?.stop ?? i.plan?.stop} target={i.levels?.target ?? i.plan?.target} />
            </Card>
          ))}{!d.ideas.length && <p>No stock passed today.</p>}</div>
          <Card title={`Why not (${d.rejected.length})`}>
            <input placeholder="Search a stock" value={find} onChange={(e) => setFind(e.target.value.toUpperCase())} />
            <ul className="facts">{d.rejected.filter((r: Any) => r.symbol.includes(find)).slice(0, 40).map((r: Any) => <li key={r.symbol}><b>{r.symbol}</b> {r.why}</li>)}</ul>
          </Card>
        </>
      ) : tab === "long" ? (
        <>
          <h1>{d.long_term.length ? `${d.long_term.length} long-term ideas to review.` : "No long-term idea: company figures are mostly missing."}</h1>
          <Card>{d.long_term.map((i: Any) => <div className="stock-row" key={i.symbol}><div className="row"><span>{stockLink(i.symbol)} · {i.status}, score {i.score?.toFixed(0)} <Industry symbol={i.symbol} /></span><Now symbol={i.symbol} /></div><Tech symbol={i.symbol} /></div>)}<p className="muted">The long-term desk shows no target chance. It is reviewed monthly.</p></Card>
        </>
      ) : <Intraday />}</Page>
    </>
  );
}

function Intraday() {
  return <><IntradayIdeas /><Page<Any> name="performance">{(p) => (
    <>
      <h1>{p.intraday.length} fake intraday trades so far, {gain(p.intraday.reduce((a: number, t: Any) => a + t.pnl, 0))} after charges.</h1>
      <Card>{p.intraday.slice(-30).reverse().map((t: Any, i: number) => <p key={i}>{t.day} {t.symbol}: {t.qty} at {t.entry.toFixed(2)}, {t.why} at {t.exit.toFixed(2)}, {gain(t.pnl)}</p>)}{!p.intraday.length && <p className="muted">Nothing yet.</p>}</Card>
      {p.reports.intraday && <Card title="Last replay on recorded days"><pre>{p.reports.intraday}</pre></Card>}
    </>
  )}</Page></>;
}

export function Buy({ pick }: { pick?: string }) {
  const [symbol, stop, target] = (pick ?? "").split("~");
  const [find, setFind] = useState("");
  return <Page<Any> name="symbols">{(d) => {
    const row = d.rows.find((r: Any) => r[0] === symbol);
    const found = find.length < 2 ? [] : d.rows.filter((r: Any) => r[0].includes(find) || r[1].toUpperCase().includes(find)).slice(0, 25);
    return (
      <>
        <h1>{row ? `${row[0]} ${row[1] === row[0] ? "" : row[1]}` : "Fake buy any NSE stock."}</h1>
        <input placeholder="Type a stock name or symbol" value={find} onChange={(e) => setFind(e.target.value.toUpperCase())} />
        {found.length > 0 && <Card>{found.map((r: Any) => <a className="row" key={r[0]} href={`#buy/${encodeURIComponent(r[0])}`} onClick={() => setFind("")}><span><b>{r[0]}</b> <span className="muted">{r[1]}</span></span><span>{price(r[2])}</span></a>)}</Card>}
        {find.length >= 2 && !found.length && <p className="muted">No stock matches.</p>}
        {row && <AnyStock key={pick} symbol={row[0]} close={row[2]} stop={Number(stop) || undefined} target={Number(target) || undefined} />}
        {row && <Stock key={row[0]} symbol={row[0]} inBuy />}
      </>
    );
  }}</Page>;
}

function AnyStock({ symbol, close, stop, target }: { symbol: string; close: number; stop?: number; target?: number }) {
  const { live, fresh } = useLive();
  const q = live?.prices[symbol];
  const at = q?.last ?? close;
  const [exits, set] = useState({ stop: stop ? stop.toFixed(2) : "", target: target ? target.toFixed(2) : "" });
  const given = Number(exits.stop) > 0 && Number(exits.target) > 0;
  const plan = given ? { symbol, stop: Number(exits.stop), target: Number(exits.target), qty: Math.max(1, Math.floor(50000 / at)) } : undefined;
  return (
    <div className="grid">
      <Card title="Price"><p className="big">₹{price(at)}</p><p className="muted">{q ? `${fresh ? "Live" : "Last seen"} at ${live!.as_of.slice(11, 19)}. Last close ${price(close)}.` : "Last close. The live price is read once you ask to buy, in market hours."}</p><p className="muted">The combined signal, charts and reasons are below. News and red flags are searched daily only for shortlisted, held and waiting stocks, so for others they show as not checked.</p></Card>
      <Card title="Stop and target (optional)">
        <label>Stop price<input type="number" value={exits.stop} onChange={(e) => set({ ...exits, stop: e.target.value })} /></label>
        <label>Target price<input type="number" value={exits.target} onChange={(e) => set({ ...exits, target: e.target.value })} /></label>
        <p className="muted">Leave both empty to hold until you sell.</p>
      </Card>
      <Card title="Fake buy"><FakeBuy key={`${symbol}${given}`} s={{ symbol, qty: Math.max(1, Math.floor(50000 / at)), plan: null, facts: { close } }} mine={plan} live={fresh ? q?.last : undefined} /></Card>
    </div>
  );
}

function Holding() {
  const { holdings } = useMine();
  const { live } = useLive();
  return (
    <Card wide title="Your open fake trades">
      {holdings.map((h: Any) => {
        const last = live?.prices[h.symbol]?.last ?? h.last;
        return <div className="stock-row" key={h.symbol}><div className="row"><span><b>{stockLink(h.symbol)}</b> <TermTag term={h.term} /> <Industry symbol={h.symbol} /><br /><span className="muted">{h.qty} at {price(h.entry)}, now {price(last)}</span></span><span className="end"><b className={tone(last - h.entry)}>{gain(h.qty * (last - h.entry))}</b><SellButton symbol={h.symbol} /></span></div><Tech symbol={h.symbol} /></div>;
      })}
      {!holdings.length && <p className="muted">You hold nothing. A Sell button shows here after a fake buy.</p>}
    </Card>
  );
}

function IntradayIdeas() {
  const [data, set] = useState<Any>();
  useEffect(() => {
    let on = true;
    const read = () => doc<Any>("intraday").then((d) => on && set(d), () => on && set(null));
    read();
    const timer = setInterval(read, 15_000);
    return () => { on = false; clearInterval(timer); };
  }, []);
  const fresh = data && Date.now() - new Date(data.as_of).getTime() < 5 * 60_000;
  return (
    <>
      <Holding />
      <p className="notice">These are not advice. All three intraday rules lost most of the money when tested on 2015 to 2026, and so did the chart levels shown here (down 92%). Practise with fake money only.</p>
      {!data?.ideas?.length ? <Card title="Today's intraday ideas"><p className="muted">None yet. They appear after 9:30 on a market day while your computer is running and signed in to Kite.</p></Card> : (
        <>
          <p className="muted">{fresh ? "Updating" : "Last updated"} {data.date} at {data.as_of.slice(11, 16)}. No new buys after {data.no_entry_after}. An approved auto-buy is sold by {data.exit_at}; an ordinary fake buy is not. Entry, stop and target are read from the chart. The automatic intraday account still uses the first 15 minutes' high and low.</p>
          <div className="ideas">{data.ideas.map((i: Any) => (
            <Card key={i.symbol} idea>
              <div><h2>{stockLink(i.symbol)} <span className="tag">{i.state}</span></h2>
                <Industry symbol={i.symbol} />
                <Now symbol={i.symbol} close={i.price} /></div>
              <div><a href={`#stock/${encodeURIComponent(i.symbol)}`} aria-label={`Chart of ${i.symbol}`}><Spark values={(i.bars5 ?? []).map((x: Any) => x[4])} /></a></div>
              <div><dl><div><dt>Today's entry</dt><dd>{price(i.buy_above)}</dd></div><div><dt>Stop</dt><dd>{price(i.stop)}</dd></div><div><dt>Target</dt><dd>{price(i.target)}</dd></div></dl>
              <p className="muted">{i.pattern ? <>Entry is above: <PatternName name={i.pattern} />. </> : null}Opened {signed(i.gap_pct, "%")}, volume {i.relative_volume.toFixed(1)} times usual.</p></div>
              <div><Tech symbol={i.symbol} /></div>
              <div><NewsBox news={i.news} /></div>
              <Actions chart symbol={i.symbol} entry={i.buy_above} stop={i.stop} target={i.target} now={i.price} intraday />
            </Card>
          ))}</div>
        </>
      )}
    </>
  );
}

export function Stock({ symbol, inBuy }: { symbol: string; inBuy?: boolean }) {
  const { fresh } = useLive();
  // opening a stock asks your computer for its candles of today
  useEffect(() => { if (fresh) fakeOrder({ symbol, side: "chart" }).catch(() => undefined); }, [symbol, fresh]);
  const [days, setDays] = useState(65);
  const [page, set] = useState<Any>();
  const [asked, setAsked] = useState("");
  useEffect(() => {
    let on = true, sent = false;
    const read = () => doc<Any>(`stock_${symbol}`).then((d) => on && set(d), () => {
      if (sent || !on) return;
      sent = true;   // ask the computer to build this page
      fakeOrder({ symbol, side: "chart" }).then(() => on && setAsked("Building the chart and analysis. It usually takes a minute or two, if your computer is on and awake."), (e: Error) => on && setAsked(e.message));
    });
    read();
    const timer = setInterval(read, 6_000);
    return () => { on = false; clearInterval(timer); };
  }, [symbol]);
  return (
    <>
      <Entries symbol={symbol} swing={page?.chart_levels?.entry} />
      <IntradayChart symbol={symbol} />
      <Buys symbol={symbol} />
      {page ? <StockView s={page} days={days} setDays={setDays} inBuy={inBuy} /> : <><p className="notice">{asked || "Loading…"}</p>{asked && !inBuy && <Buy pick={symbol} />}</>}
    </>
  );
}

/** The newest price drawn into the 5-minute candle now forming. Candle times are India clock time. */
function withTick(bars: Any[] | undefined, live: Live | undefined, symbol: string): Any[] {
  const q = live?.prices[symbol];
  if (!bars?.length || !q) return bars ?? [];
  const at = Math.floor((new Date(live!.as_of).getTime() / 1000 + 19800) / 300) * 300;
  const last = bars[bars.length - 1];
  if (at < last[0]) return bars;
  if (at > last[0]) return [...bars, [at, q.last, q.last, q.last, q.last, 0]];
  return [...bars.slice(0, -1), [at, last[1], Math.max(last[2], q.last), Math.min(last[3], q.last), q.last, last[5]]];
}

/** A stock can be bought two ways, each with its own entry. Say which is which before anything else. */
function Entries({ symbol, swing }: { symbol: string; swing?: number }) {
  const [today, set] = useState<number>();
  useEffect(() => { doc<Any>("intraday").then((d) => set(d.ideas.find((i: Any) => i.symbol === symbol)?.buy_above), () => {}); }, [symbol]);
  if (!today || !swing) return null;
  return <p className="notice"><b>{symbol} has two entries because they are two different trades.</b> Intraday, sold today: buy above {price(today)}. Swing, held days to weeks: buy above {price(swing)}. Pick one.</p>;
}

/** What can be seen on the chart, in words, with the prices each pattern points to. Tap a name to learn it. */
const lean = (shapes?: Shape[]) => { const sides = new Set((shapes ?? []).map((p) => p.side)); return sides.size === 2 ? "mixed" : sides.has("up") ? "up" : sides.has("down") ? "down" : "none"; };

/** Whether the patterns on the shorter and the longer chart point the same way. */
function Agree({ short, long }: { short: [string, Shape[] | undefined]; long: [string, Shape[] | undefined] }) {
  if (!short[1] || !long[1]) return null;
  const a = lean(short[1]), b = lean(long[1]);
  if (a === "none" && b === "none") return <p className="muted">No clear pattern on the {short[0]} or {long[0]} chart.</p>;
  if (a === "none" || b === "none") { const [name, side] = a === "none" ? [long[0], b] : [short[0], a]; return <p className="muted">Only the {name} chart has a clear pattern ({side === "mixed" ? "mixed" : `pointing ${side}`}).</p>; }
  const same = a === b && a !== "mixed";
  return <p><span className={`tag ${same ? (a === "up" ? "up" : "down") : ""}`}>{same ? "agrees" : "conflicts"}</span> <span className="muted">{(same ? `${short[0]} and ${long[0]} patterns both point ${a}.` : `${short[0]} patterns point ${a === "mixed" ? "both ways" : a}, ${long[0]} patterns point ${b === "mixed" ? "both ways" : b}.`).replace(/^./, (x) => x.toUpperCase())}</span></p>;
}

function Patterns({ shapes, candles, pick }: { shapes?: Shape[]; candles?: Any[]; pick: (name?: string) => void }) {
  if (!shapes) return null;
  return (
    <>
      <p><b>Patterns on this chart</b> <span className="muted">tap a name to light it up on the chart and see what it means</span></p>
      {shapes.map((p) => <div className="row" key={p.name}><span><PatternName name={p.name} pick={pick} /> <span className="tag">{p.status}</span><br />
        <span className="muted">{p.side === "up" ? `Buy above ${price(p.level)} · stop ${price(p.stop)} · target ${price(p.target)}`
          : `Warning: a fall below ${price(p.level)} points to ${price(p.target)}. Wrong if it rises above ${price(p.stop)}.`}</span></span></div>)}
      {!shapes.length && <p className="muted">No clear chart pattern right now.</p>}
      {candles && <>
        <p><b>Candle signals</b> <span className="muted">last 3 finished candles</span></p>
        {candles.map((p) => <div className="row" key={p.name}><span><PatternName name={p.name} pick={pick} /> <span className={`tag ${p.side === "up" ? "up" : p.side === "down" ? "down" : ""}`}>{SIDES[p.side]}</span></span><span className="muted">{when(p.time)}</span></div>)}
        {!candles.length && <p className="muted">None in the last 3 candles.</p>}
      </>}
      {(shapes.length > 0 || !!candles?.length) && <p className="muted">A pattern is only a reading of the chart. It can fail, and no single one is tested on past prices here.</p>}
    </>
  );
}

/** Intraday times are seconds that read as India clock time; daily ones are dates. */
const when = (t: string | number) => typeof t === "number" ? `${new Date(t * 1000).toISOString().slice(0, 16).replace("T", " ")} IST` : t.slice(0, 10);

const SIDES: Record<string, string> = { up: "positive", down: "negative", neutral: "neutral" };

function PatternName({ name, pick }: { name: string; pick?: (name?: string) => void }) {
  const [open, setOpen] = useState(false);
  const info = PATTERNS[name];
  const label = name[0].toUpperCase() + name.slice(1);
  if (!info) return <b>{label}</b>;
  return (
    <span className="pattern">
      <button type="button" aria-expanded={open} title={`${SIDES[info.side]}: ${info.means}`} onClick={() => { setOpen(!open); pick?.(open ? undefined : name); }}>{label}</button>
      {open && <span className="tip" onClick={() => setOpen(false)}>
        <b className={info.side === "up" ? "up" : info.side === "down" ? "down" : ""}>Usually read as {SIDES[info.side]}.</b>
        <span><b>What it is:</b> {info.is}</span>
        <span><b>What it suggests:</b> {info.means}</span>
        <span><b>Watch out:</b> {info.care}</span>
        <span className="muted">{RECORD}</span>
      </span>}
    </span>
  );
}

/** Today's 5-minute candles, moving with the live price, with patterns and levels. */
function IntradayChart({ symbol }: { symbol: string }) {
  const [list, set] = useState<Any>();
  const [own, setOwn] = useState<Any>();
  useEffect(() => {
    let on = true;
    const read = () => {
      doc<Any>("intraday").then((d) => on && set(d), () => {});
      doc<Any>(`today_${symbol}`).then((d) => on && setOwn(d), () => {});
    };
    read();
    const timer = setInterval(read, 20_000);
    return () => { on = false; clearInterval(timer); };
  }, [symbol]);
  const [focus, setFocus] = useState<string>();
  const buys = useBuys(symbol);
  const idea = list?.ideas.find((i: Any) => i.symbol === symbol);
  // the list stops updating in the afternoon; a later reading of the same day takes over
  const later = own && idea && own.date === list.date && Date.parse(own.as_of) - Date.parse(list.as_of) > 120_000;
  const source = later ? own : idea ?? own, date = idea && !later ? list.date : own?.date;
  const marks = useMemo(() => buys.filter((b) => b.day === date).map((b) => ({ time: slot(b.at), price: b.price })), [buys, date]);
  const { live, fresh } = useLive();
  const [span, setSpan] = useState<5 | 15>(5);
  const m15 = own?.date === date ? own?.m15 : undefined;
  const long = span === 15 && m15 ? m15 : undefined;
  const bars = withTick(source?.bars5, live?.date === date ? live : undefined, symbol);
  const up = source?.shapes?.find((p: Shape) => p.side === "up");
  const entry = idea?.buy_above ?? up?.level, stop = idea?.stop ?? up?.stop, target = idea?.target ?? up?.target;
  const levels = useMemo<Level[]>(() => entry ? [{ price: entry, title: "buy above", color: "--blue" }, { price: stop, title: "stop", color: "--down" }, { price: target, title: "target", color: "--up" }] : [], [entry, stop, target]);
  if (!bars.length) return null;
  return (
    <Card wide title={long ? `Intraday: ${symbol}, 15-minute candles, last 5 days` : `Intraday (today only): ${symbol}, 5-minute candles, ${date}`}>
      {entry && <p><b>Today's buy above {price(entry)} · Target {price(target)} · Stop {price(stop)}</b> {idea && <span className="tag">{idea.state}</span>}</p>}
      {live?.prices[symbol] && <p className="muted">{fresh ? "● Live" : "Last seen"} {price(live.prices[symbol].last)} at {live.as_of.slice(11, 19)}. The last candle moves with it.</p>}
      {m15 && <div className="tabs"><button className={!long ? "on" : ""} onClick={() => { setSpan(5); setFocus(undefined); }}>5-minute, today</button><button className={long ? "on" : ""} onClick={() => { setSpan(15); setFocus(undefined); }}>15-minute, last 5 days</button></div>}
      <Candles key={`${symbol}-${long ? 15 : 5}`} bars={long ? long.bars : bars} levels={levels} days={long ? 130 : 80} shapes={long ? long.shapes : source?.shapes} signals={long ? undefined : source?.candles} focus={focus} setFocus={setFocus} bought={long ? undefined : marks} />
      {m15 && <Agree short={["5-minute", source?.shapes]} long={["15-minute", m15.shapes]} />}
      <Patterns shapes={long ? long.shapes : source?.shapes} candles={long ? undefined : source?.candles} pick={setFocus} />
      {entry && <Actions symbol={symbol} entry={entry} stop={stop} target={target} now={live?.prices[symbol]?.last} intraday />}
    </Card>
  );
}

/** India clock time as the intraday chart counts it, to the start of its 5-minute candle. */
const slot = (at: string) => Math.floor(Date.parse(`${at.slice(0, 19)}Z`) / 1000 / 300) * 300;

function useBuys(symbol: string): Any[] {
  const [buys, set] = useState<Any[]>([]);
  useEffect(() => {
    let on = true;
    const read = () => doc<Any>("buys").then((d) => on && set(d.buys[symbol] ?? []), () => {});
    read();
    const timer = setInterval(read, 30_000);
    return () => { on = false; clearInterval(timer); };
  }, [symbol]);
  return buys;
}

/** One buy with the chart and patterns as they stood then. It does not change afterwards. */
function BuyThen({ buy }: { buy: Any }) {
  const intraday = buy.minute.bars.length > 3;
  const [view, setView] = useState<"daily" | "minute">("daily");
  const [focus, setFocus] = useState<string>();
  const seen = buy[view];
  const marks = useMemo(() => [{ time: seen.bars.at(-1)?.[0], price: buy.price }], [seen, buy.price]); // the last candle seen before the buy
  const levels = useMemo<Level[]>(() => [{ price: buy.price, title: "bought at", color: "--blue" }], [buy.price]);
  return (
    <>
      <p><b>Bought {buy.qty} at {price(buy.price)}</b> on {buy.day}, {buy.reconstructed ? "about " : ""}{buy.at.slice(11, 16)}. {buy.reconstructed && <span className="tag">reconstructed from past prices</span>}</p>
      <div className="tabs"><button className={view === "daily" ? "on" : ""} onClick={() => { setView("daily"); setFocus(undefined); }}>Daily, as of then</button>{intraday && <button className={view === "minute" ? "on" : ""} onClick={() => { setView("minute"); setFocus(undefined); }}>That day up to the buy</button>}</div>
      {seen.bars.length ? <>
        <Candles key={view} bars={seen.bars} levels={levels} days={view === "daily" ? 65 : 80} shapes={seen.shapes} signals={seen.candles} focus={focus} setFocus={setFocus} bought={marks} />
        <Patterns shapes={seen.shapes} candles={seen.candles} pick={setFocus} />
      </> : <p className="muted">No candles stored from then.</p>}
    </>
  );
}

function Buys({ symbol }: { symbol: string }) {
  const buys = useBuys(symbol);
  if (!buys.length) return null;
  return <Card wide title="When you bought: what the chart showed then">{buys.map((b) => <BuyThen key={b.day} buy={b} />)}</Card>;
}

/** The combined signal. What it says depends on whether you hold the stock. */
function Verdict({ s }: { s: Any }) {
  const v = s.verdict;
  const { holdings } = useMine();
  const { live } = useLive();
  if (!v) return null;
  const held = holdings.find((h: Any) => h.symbol === s.symbol);
  const entry = s.chart_levels?.entry, now = live?.prices[s.symbol]?.last;
  const word: string = held ? v.held : v.new;
  const line = word === "exit" ? "The signals have turned against it. Consider selling."
    : word === "hold" ? "Nothing strong enough against it to sell. Your stop still protects you."
    : word === "avoid" ? "Do not buy."
    : word === "buy" ? (entry && (now == null || now < entry) ? `Enough points to buy, but only if it rises to ${price(entry)}.` : "Enough points to buy.")
    : `Not enough in its favour yet: ${v.score} points, ${v.buy_at_least} needed.`;
  return (
    <Card wide title="Combined signal">
      <p><span className={`verdict ${word}`}>{word.toUpperCase()}</span> <span className="muted">{held ? "you hold it" : "you do not hold it"}</span></p>
      <p><b>{line}</b></p>
      {!!v.veto.length && <p className="down">Red flag: {v.veto.join(", ")}</p>}
      {!!v.for.length && <><p className="muted">In favour</p><ul>{v.for.map((t: string) => <li key={t}>{t}</li>)}</ul></>}
      {!!v.against.length && <><p className="muted">Against</p><ul>{v.against.map((t: string) => <li key={t}>{t}</li>)}</ul></>}
      {!!v.unchecked.length && <p className="muted">Not checked yet: {v.unchecked.join(", ")}.</p>}
      <p className="muted">Score {v.score}, from finished days up to {v.as_of_day}. News counts in the score now. Tested on past prices without news and red flags, buying on it (bands included) made -4.5% a year in 2011–2018 and +0.4% in 2019–2026, far behind the Nifty’s +7.4% and +11.1%, so read it as a summary of the charts, not a tip. It changes no automatic trade.</p>
    </Card>
  );
}

function BandSignals({ s }: { s: Any }) {
  const b = s.band_signals;
  if (!b) return null;
  return (
    <Card title="Bollinger bands and envelope">
      {b.signals.length ? <ul className="facts">{b.signals.map((x: Any) => <li key={x.name}><b className={x.tone === "down" ? "down" : ""}>{x.name[0].toUpperCase() + x.name.slice(1)}.</b> {x.tested}</li>)}</ul>
        : <p>No signal. The last close is inside both.</p>}
      <dl><div><dt>Bollinger, top</dt><dd>{price(b.bollinger[2])}</dd></div><div><dt>Middle</dt><dd>{price(b.bollinger[1])}</dd></div><div><dt>Bottom</dt><dd>{price(b.bollinger[0])}</dd></div></dl>
      <dl><div><dt>Envelope, top</dt><dd>{price(b.envelope[2])}</dd></div><div><dt>Bottom</dt><dd>{price(b.envelope[0])}</dd></div></dl>
      <p className="muted">Tick them under the chart to draw them. Neither changes an automatic trade.</p>
    </Card>
  );
}

/** Levels over a rising price, with how often each kind turned a stock back before. */
function Stall({ s, live }: { s: Any; live?: number }) {
  const t = s.stall;
  if (!t) return null;
  const now = live ?? t.close;
  const past = (p: Any) => {
    if (!p) return "Not tested on past prices yet.";
    const last = p.periods.at(-1);
    return `Reached ${last.reached_pct.toFixed(0)}% of the time. Then turned back ${last.turned_pct.toFixed(0)}%, against ${last.chance_pct.toFixed(0)}% at an ordinary price as far away. ${p.means_something ? "Better than chance in both test periods." : p.periods.every((x: Any) => x.turned_pct - x.chance_pct >= 2) ? "Only slightly better than chance, below the bar set before testing." : "No better than chance."}`;
  };
  return (
    <Card title="Where it may pause">
      <p>{t.on_run ? <b>It is on a run.</b> : "It is not on a run at the moment, so this matters less."}</p>
      {t.levels.length ? <ul className="facts">{t.levels.map((l: Any) => <li key={l.kind}>
        <b>{l.kind[0].toUpperCase() + l.kind.slice(1)}: {price(l.price)}</b> {l.price > now ? `· ${(100 * (l.price / now - 1)).toFixed(1)}% above` : <span className="up">· passed today</span>}
        <br /><span className="muted">{past(l.past)}</span></li>)}</ul> : <p className="muted">No level nearby above the price.</p>}
      <p className="muted">Levels are worked out from finished days up to {t.as_of_day}. They change no trade.</p>
    </Card>
  );
}

/** War, rates, oil, policy and the like: headlines about no one company. Unchecked. */
function MarketEvents() {
  const data = useWatch();
  const items: Any[] = data?.market ?? [];
  if (!items.length) return null;
  const newest = [...items].sort((a, b) => b.date.localeCompare(a.date));
  return (
    <Card wide title="Events that can move the market (not yet checked)">
      <LastChecked data={data} />
      <div className="feed">{newest.map((i) => <FeedItem key={i.url} url={i.url} title={i.title}
        head={<>{i.urgent && <span className="tag down">urgent</span>} <b>{i.topic}</b> · {newsTime(i.date)}{i.seen ? ` · picked up ${clockTime(i.seen)}` : ""} · {i.feed}</>}
        note={i.touches ? `Counts as ${i.touches}` : "Background only: this headline moves no stock's points"} />)}</div>
      <p className="muted">Newest first, {newest.length} in the list: scroll for more. Where a headline says what it counts as, it moves those stocks' verdicts and can stop a fake buy. This is a rough reading that could not be tested on past prices.</p>
    </Card>
  );
}

/** Headlines the free watcher matched. Unchecked and unscored. */
function Watched({ symbol }: { symbol?: string }) {
  const data = useWatch();
  const shown: Any[] = (data?.items ?? []).filter((i: Any) => !symbol || i.symbol === symbol);
  if (!shown.length) return null;
  return (
    <Card wide title="Latest headlines (not yet checked)">
      <LastChecked data={data} />
      <div className="feed">{shown.map((i) => <FeedItem key={i.symbol + i.url} url={i.url} title={i.title}
        head={<>{i.urgent && <span className="tag down">urgent</span>} {newsTime(i.date)}{i.seen ? ` · picked up ${clockTime(i.seen)}` : ""} · {symbol ? "" : <>{stockLink(i.symbol)} · </>}{i.feed}</>}
        note={[i.summary, i.view && `Claude's reading of the headline: ${i.view}`].filter(Boolean).join(" · ")} />)}</div>
      <p className="muted">Newest first. Scroll for more. Picked up by keyword.</p>
    </Card>
  );
}

function StockView({ s, days, setDays, inBuy }: { s: Any; days: number; setDays: (d: number) => void; inBuy?: boolean }) {
  const { data: saved } = useLoad(plans, "plans");
  const { live, fresh } = useLive();
  const q = live?.prices[s.symbol];
  const buys = useBuys(s.symbol);
  const marks = useMemo(() => buys.map((b) => ({ time: b.day, price: b.price })), [buys]);
  const [frame, setFrame] = useState<"daily" | "weekly">("daily");
  const week = frame === "weekly" ? s.weekly : undefined;
  const [now, setNow] = useState<Any>();
  useEffect(() => {
    let on = true;
    const read = () => doc<Any>(`today_${s.symbol}`).then((d) => on && setNow(d), () => {});
    setNow(undefined);
    read();
    const timer = setInterval(read, 60_000);
    return () => { on = false; clearInterval(timer); };
  }, [s.symbol]);
  // patterns re-read in market hours, until the stored daily candles catch up
  const early = now?.daily && now.date > String(s.bars.at(-1)?.[0]) ? now : undefined;
  const shapes = early ? early.daily.shapes : s.shapes, signals = early ? early.daily.candles : s.candles;
  const mine = saved?.[s.symbol];
  const [focus, setFocus] = useState<string>();
  const chart = s.chart_levels;
  const levels = useMemo<Level[]>(() => {
    const entry = chart?.entry ?? s.plan?.entry_about, stop = mine?.stop ?? chart?.stop ?? s.plan?.stop, target = mine?.target ?? chart?.target ?? s.plan?.target;
    return stop ? [{ price: entry, title: chart ? "swing buy above" : "entry", color: "--blue" }, { price: stop, title: mine ? "my stop" : "stop", color: "--down" },
      { price: target, title: mine ? "my target" : "target", color: "--up" }] : [];
  }, [s, mine]);
  return (
    <>
      <h1>{s.symbol}: {s.status === "signal" ? "passed the screen." : s.status === "watch" ? "watch only." : "not an idea today."}</h1>
      <p><Industry symbol={s.symbol} /></p>
      <p className="muted">{s.name} · score {s.score?.toFixed(0) ?? "none"}, {s.missing?.toFixed(0)}% of it missing · fake money</p>
      <div className="stackpage">
        <Card full title="Technical indicators"><Tech symbol={s.symbol} /></Card>
        <Card full title={chart ? `Swing (days to weeks): ${frame} candles` : "Price"}>
          {s.weekly && <div className="tabs"><button className={!week ? "on" : ""} onClick={() => { setFrame("daily"); setFocus(undefined); }}>Daily</button><button className={week ? "on" : ""} onClick={() => { setFrame("weekly"); setFocus(undefined); }}>Weekly, about 2 years</button></div>}
          {!week && <div className="tabs">{[[22, "1 month"], [65, "3 months"], [130, "6 months"]].map(([d, n]) => <button key={d} className={days === d ? "on" : ""} onClick={() => setDays(d as number)}>{n}</button>)}</div>}
          <PriceHead s={s} live={live} fresh={fresh} levels={levels} />
          <Candles key={`${s.symbol}-${frame}`} bars={week ? week.bars : s.bars} levels={levels} days={week ? 104 : days} shapes={week ? week.shapes : shapes} signals={week ? undefined : signals} focus={focus} setFocus={setFocus} bought={week ? undefined : marks} today={q && !week ? { time: live!.date, open: q.open, high: q.high, low: q.low, close: q.last } : undefined} />
          {early && <p className="muted"><span className="tag">provisional</span> Patterns read at {early.as_of.slice(11, 16)}{early.date === live?.date ? "" : ` on ${early.date}`} with that day's unfinished candle. They can change until the close.</p>}
          {s.weekly && <Agree short={["daily", shapes]} long={["weekly", s.weekly.shapes]} />}
          {week && <p className="muted">Weekly patterns use finished weeks only.</p>}
          <Patterns shapes={week ? week.shapes : shapes} candles={week ? undefined : signals} pick={setFocus} />
        </Card>
      </div>
      <div className="packed">
        <Verdict s={s} />
        {!inBuy && <Card title="Fake buy"><FakeBuy key={mine?.created_at ?? "system"} s={s} mine={mine} live={fresh ? q?.last : undefined} /></Card>}
        {chart && <Card title="Swing levels (days to weeks)">
          <dl><div><dt>Buy above</dt><dd>{price(chart.entry)}</dd></div><div><dt>Stop</dt><dd>{price(chart.stop)}</dd></div><div><dt>Target</dt><dd>{price(chart.target)}</dd></div></dl>
          <ul className="facts"><li><b>Entry:</b> {chart.entry_why}.</li><li><b>Stop:</b> {chart.stop_why}.</li><li><b>Target:</b> {chart.target_why}.</li></ul>
          <p className="muted">Gain {((chart.target - chart.entry) / (chart.entry - chart.stop)).toFixed(1)} rupees for each rupee risked. <LevelsTest /></p>
          <AutoBuy symbol={s.symbol} entry={chart.entry} stop={chart.stop} target={chart.target} qty={s.qty} />
        </Card>}
        <Card title={chart ? "If you buy right now" : "Plan from the daily range"}>
          {s.plan?.stop ? <>
            {chart ? <><p>Buying at today's price without waiting: stop {price(mine?.stop ?? s.plan.stop)}, target {price(mine?.target ?? s.plan.target)}, {mine?.qty ?? s.qty} shares.</p>
              <details><summary>How the automatic fake accounts plan it</summary><p className="muted">They use the last close {price(s.plan.entry_about)}, stop {price(s.plan.stop)}, target {price(s.plan.target)}, {s.qty} shares, {rupees(s.risk_rs)} at risk. This is not a second entry for you.</p></details></>
              : <p>Planned from the last close {price(s.plan.entry_about)} (a buy fills at the live price). Stop {price(s.plan.stop)}, target {price(s.plan.target)}. {s.qty} shares, {rupees(s.risk_rs)} at risk.</p>}
            <p><b>Cancel if</b> {s.cancel}.</p>{!chart && mine && <p><b>Your plan:</b> stop {price(mine.stop)}, target {price(mine.target)}, {mine.qty} shares.</p>}
            <div className="actions">{!chart && <AutoBuy symbol={s.symbol} entry={s.plan.entry_about} stop={mine?.stop ?? s.plan.stop} target={mine?.target ?? s.plan.target} qty={mine?.qty ?? s.qty} />}<a className="button ghost" href={`#scenario/${s.symbol}`}>{mine ? "Change my plan" : "Set my own stop and target"}</a></div>
          </> : <p className="muted">No trade plan.</p>}
        </Card>
        <BandSignals s={s} />
        <Stall s={s} live={fresh ? q?.last : undefined} />
        <Card title="Reasons for"><ul className="facts">{s.for.map((r: string) => <li key={r}>✓ {r}</li>)}</ul></Card>
        <Card title="Reasons against"><ul className="facts">{s.against.map((r: string) => <li key={r}>✗ {r}</li>)}{s.unchecked.map((r: string) => <li key={r}>? not checked: {r}</li>)}</ul></Card>
        <Card title="Score by layer"><Radar rows={s.layers} /><Bars max={100} rows={s.layers.map((l: Any) => ({ label: l.name.replace("_", " "), value: l.score, note: l.note }))} /></Card>
        <Card title="What adds up to the score"><Bars rows={s.layers.filter((l: Any) => l.score != null).map((l: Any) => ({ label: l.name.replace("_", " "), value: ((l.score - 50) * l.weight) / 100 }))} format={(v) => signed(v)} /><p className="muted">Points above or below neutral.</p></Card>
        <Card title="Your note (this does not buy anything)"><Decide symbol={s.symbol} /></Card>
        <Card title="News">{s.news.length ? <div className="feed">{s.news.map((n: Any, i: number) => <FeedItem key={i} url={n.url} title={n.title} head={`${newsTime(n.date)} · ${n.tone > 0 ? "good" : n.tone < 0 ? "bad" : "neutral"}`} />)}</div> : <p className="muted">No news stored.</p>}</Card>
        <Watched symbol={s.symbol} />
      </div>
      <div className="stack"><h2>Ask about {s.symbol}</h2><div className="grid"><Talk key={s.symbol} symbol={s.symbol} fixed /></div></div>
    </>
  );
}

function LevelsTest() {
  const { data } = useLoad<Any>(() => doc("settings"), "settings");
  const text: string = data?.levels_test ?? "";
  if (!text) return <>These levels have not been tested on past prices yet.</>;
  const lost = /Chart levels: -/.test(text.split("Swing")[1] ?? "");
  return <>For swing trades, past test: {text.split("\n").at(-1)!.replace("Result: ", "")}{lost ? " They still lost money." : ""}</>;
}

function PriceHead({ s, live, fresh, levels }: { s: Any; live?: Live; fresh: boolean; levels: Level[] }) {
  const { data: book } = useLoad<Any>(() => doc("portfolio"), "portfolio");
  const q = live?.prices[s.symbol];
  const last = s.bars.at(-1);
  if (!last) return null;
  // finished days before the price being shown
  const past = q ? s.bars.filter((b: Any) => b[0] < live!.date) : s.bars.slice(0, -1);
  const now = q?.last ?? last[4];
  const [open, high, low] = q ? [q.open, q.high, q.low] : [last[1], last[2], last[3]];
  const move = (from: number) => `${now >= from ? "▲" : "▼"} ${price(Math.abs(now - from))} (${signed(100 * (now / from - 1), "%")})`;
  const previous = past.at(-1)?.[4];
  const color = previous == null || now >= previous ? "var(--blue)" : "var(--red)";
  const held = (live?.mine.holdings ?? book?.desks.find((d: Any) => d.desk === "mine")?.holdings)?.find((h: Any) => h.symbol === s.symbol);
  const yearHigh = s.year && Math.max(s.year.high, high), yearLow = s.year && Math.min(s.year.low, low);
  const chips: [string, string][] = [
    ["Previous close", previous == null ? "none" : price(previous)], ["Open", price(open)], ["Day high", price(high)], ["Day low", price(low)],
    ...[["In 1 week", 5], ["In 1 month", 21], ["In 3 months", 63], ["In 6 months", 126]].filter(([, n]) => past.length >= (n as number))
      .map(([name, n]) => [name, signed(100 * (now / past[past.length - (n as number)][4] - 1), "%")] as [string, string]),
    ...(s.year ? [["52-week high", `${price(yearHigh)} (${signed(100 * (now / yearHigh - 1), "%")})`], ["52-week low", `${price(yearLow)} (${signed(100 * (now / yearLow - 1), "%")})`]] as [string, string][] : []),
  ];
  return (
    <>
      <p style={{ margin: 0 }}><b style={{ fontSize: "1.8rem" }}>₹{price(now)}</b>{" "}
        {previous != null && <b style={{ color }}>{move(previous)}</b>}</p>
      <p className="muted">{q ? live!.closing ? `Close of ${live!.date}, provisional until the next morning. Change from the previous close.`
        : `${fresh ? "Live" : "Last seen"} at ${live!.as_of.slice(11, 19)}, change from the previous close.`
        : `Close of ${last[0]}, not live. Live prices show in market hours while your computer is running.`}</p>
      <div style={{ display: "grid", gap: 8 }} className="chips">
        {chips.map(([name, value]) => <span key={name}><span className="muted">{name}</span><br /><b>{value}</b></span>)}
      </div>
      {held && <p><b>You hold {held.qty}</b> bought at {price(held.entry)}: price {move(held.entry)}, {gain(held.qty * (now - held.entry))} before selling charges.</p>}
      {levels.length > 0 && <p className="muted">{levels.map((l) => `${l.title[0].toUpperCase()}${l.title.slice(1)} ${price(l.price)} is ${Math.abs(100 * (l.price / now - 1)).toFixed(1)}% ${l.price >= now ? "above" : "below"}`).join(" · ")}</p>}
    </>
  );
}

/** What your own account holds and is waiting on, from the newest figures. */
function useMine(): { holdings: Any[]; requests: Any[]; value: number; cash: number } {
  const { live } = useLive();
  const { data } = useLoad<Any>(() => doc("portfolio"), "portfolio");
  const desk = data?.desks.find((d: Any) => d.desk === "mine");
  return { holdings: live?.mine.holdings ?? desk?.holdings ?? [], requests: live?.mine.requests ?? desk?.requests ?? [], value: live?.mine.value ?? desk?.value ?? 500000, cash: live?.mine.cash ?? desk?.cash ?? 500000 };
}

function FakeBuy({ s, mine, live }: { s: Any; mine?: Plan; live?: number }) {
  const account = useMine();
  const held = account.holdings.find((h) => h.symbol === s.symbol);
  const waiting = account.requests.some((r) => r.symbol === s.symbol && r.status === "waiting");
  const [qty, setQty] = useState<number>(mine?.qty ?? (s.qty || 1));
  const exit = mine ?? s.plan;
  const [auto, setAuto] = useState(true);
  const [said, say] = useState("");
  const [busy, setBusy] = useState(false);
  const warnings = useWarnings(s.symbol, held ? 0 : qty * (live ?? s.facts?.close ?? 0));
  const [term, setTerm] = useState<"swing" | "intraday" | "long">("swing");
  const send = (side: "buy" | "sell" | "cancel" | "update") => {
    setBusy(true);
    const exits = (side === "update" || (side === "buy" && auto)) && exit?.stop ? { stop: exit.stop, target: exit.target } : {};
    fakeOrder({ symbol: s.symbol, side, ...(side === "buy" ? { qty, term } : {}), ...exits })
      .then(() => say(side === "cancel" ? "Waiting orders for this stock will be cancelled." : side === "update" && !live ? "Recorded. It applies when live prices start in market hours, or else at the next open."
        : live ? `Fake ${side} sent. It fills at the live price within a minute. Check Portfolio, My fake trades.`
          : `Fake ${side} recorded, not filled yet: your computer is not sending live prices. It fills when they start in market hours today, or else at the next open.`),
        (e: Error) => say(e.message))
      .finally(() => setBusy(false));
  };
  return (
    <>
      <label>Shares <input type="number" min={1} value={qty} onChange={(e) => setQty(Math.max(1, Math.floor(Number(e.target.value))))} /></label>
      {s.facts?.close && <p className="muted">About {rupees(qty * s.facts.close)} at the last close.</p>}
      {exit?.stop && <label><input type="checkbox" checked={auto} onChange={(e) => setAuto(e.target.checked)} /> Sell automatically at {mine ? "my" : "the"} stop {price(exit.stop)} or target {price(exit.target)}</label>}
      {!held && <label>Type of trade <select value={term} onChange={(e) => setTerm(e.target.value as typeof term)}><option value="swing">Swing (days to weeks)</option><option value="intraday">Intraday (sold by 3:10)</option><option value="long">Long term (months)</option></select></label>}
      {held && <p><b>You hold {held.qty}</b> <TermTag term={held.term} /> bought at {price(held.entry)}{held.stop ? `, stop ${price(held.stop)}` : ""}.</p>}
      <Warn items={warnings} />
      <div className="actions">
        {!held && <button className="primary" disabled={busy} onClick={() => send("buy")}>{live ? `Fake buy now at about ${price(live)}` : "Fake buy"}</button>}
        {held && <button className="primary" disabled={busy} onClick={() => send("sell")}>{live ? `Fake sell now at about ${price(live)}` : "Fake sell"}</button>}
        {held && exit?.stop && <button disabled={busy} onClick={() => send("update")}>Use these stop and target now</button>}
        {waiting && <button disabled={busy} onClick={() => send("cancel")}>Cancel waiting</button>}
      </div>
      <p className="muted">{said || "Pretend money only. Nothing is sent to Zerodha."}</p>
    </>
  );
}

function Decide({ symbol, after }: { symbol: string; after?: () => void }) {
  const [note, set] = useState("");
  const [said, say] = useState("");
  const save = (decision: Note["decision"]) => addNote({ symbol, decision, note }).then(() => { say("Saved."); set(""); after?.(); }, (e: Error) => say(e.message));
  return (
    <>
      <textarea placeholder="Why? (optional)" value={note} onChange={(e) => set(e.target.value)} maxLength={4000} />
      <div className="tabs write"><button onClick={() => save("take")}>I would take it</button><button onClick={() => save("skip")}>I would skip it</button><button onClick={() => save("note")}>Just a note</button></div>
      <p className="muted">{said || "This only records your view. It places no order."}</p>
    </>
  );
}

export function Scenario({ symbol }: { symbol?: string }) {
  return <Page<Any> name="ideas">{(d) => {
    const chosen = symbol ?? d.ideas.find((i: Any) => i.qty)?.symbol;
    if (!chosen) return <p>No idea to try today.</p>;
    return (
      <>
        <select value={chosen} onChange={(e) => (location.hash = `scenario/${e.target.value}`)}>{[...new Set([chosen, ...d.ideas.filter((i: Any) => i.qty).map((i: Any) => i.symbol)])].map((s) => <option key={s as string}>{s as string}</option>)}</select>
        <Page<Any> name="settings">{(cfg) => <Page<Any> name={`stock_${chosen}`}>{(s) => s.paths?.length ? <Lab key={chosen} s={s} cfg={cfg} /> : <p>No simulation for {chosen}.</p>}</Page>}</Page>
      </>
    );
  }}</Page>;
}

function Lab({ s, cfg }: { s: Any; cfg: Any }) {
  const { data: saved } = useLoad(plans, "plans");
  if (!saved) return <p className="muted">Loading…</p>;
  return <LabBody s={s} cfg={cfg} saved={saved[s.symbol]} />;
}

function LabBody({ s, cfg, saved }: { s: Any; cfg: Any; saved?: Plan }) {
  const close = s.facts.close, atr = s.facts.atr, sessions = s.max_sessions;
  const system = { stop: Math.round(s.plan.stop * 100) / 100, target: Math.round(s.plan.target * 100) / 100, qty: s.qty, shock: 0 };
  const [v, set] = useState(saved ? { stop: saved.stop, target: saved.target, qty: saved.qty, shock: 0 } : system);
  const [said, say] = useState("");
  const ok = v.stop > 0 && v.stop < close && v.target > close && v.qty >= 1;
  const run = (p: typeof system) => walk(s.paths, { close, stop: p.stop, targetR: (p.target - close) / (close - p.stop), trail: 0, qty: p.qty, sessions, slip: cfg.slippage_pct / 100, shock: p.shock, costs: cfg.costs });
  const out = useMemo(() => run(ok ? v : system), [v, s]);
  const base = useMemo(() => run(system), [s]);
  const step = Math.max(0.05, Math.round(atr * 5) / 100);
  const field = (key: "stop" | "target" | "qty" | "shock", label: string, min: number, max: number, by: number) => (
    <label key={key}>{label}
      <input type="number" min={min} max={max} step={by} value={v[key]} onChange={(e) => { say(""); set({ ...v, [key]: Number(e.target.value) }); }} />
      <input type="range" aria-label={label} min={min} max={max} step={by} value={v[key]} onChange={(e) => { say(""); set({ ...v, [key]: Number(e.target.value) }); }} />
    </label>
  );
  const round = (x: number) => Math.round(x * 100) / 100;
  const figures = (p: typeof system, o: typeof out): [string, string][] => [
    ["Stop", price(p.stop)], ["Target", price(p.target)], ["Shares", String(p.qty)],
    ["Lose if stopped", rupees(p.qty * (close - p.stop))], ["Gain at target", rupees(p.qty * (p.target - close))],
    ["Gain for each rupee risked", ((p.target - close) / (close - p.stop)).toFixed(2)],
    ["Share of the account", `${((100 * p.qty * close) / cfg.cash).toFixed(1)}%`],
    ["Chance of target", `${(100 * o.pTarget).toFixed(0)}%`], ["Chance of stop", `${(100 * o.pStop).toFixed(0)}%`],
    ["Average result", gain(o.average)], ["Worst 1 in 20", gain(o.worst)],
  ];
  const mine = figures(ok ? v : system, out), theirs = figures(system, base);
  const keep = () => savePlan({ symbol: s.symbol, stop: round(v.stop), target: round(v.target), qty: Math.floor(v.qty) })
    .then(() => say("Saved. This is now your plan for this stock."), (e: Error) => say(e.message));
  return (
    <>
      <h1>{ok ? `About ${Math.round(100 * out.pTarget)} in 100 paths reach your target first.` : "The stop must be below the price and the target above it."}</h1>
      <p className="muted">Entry is near {price(close)}. A fake buy fills at the next market open, so the entry cannot be chosen.{saved ? " Showing your saved plan." : ""}</p>
      <div className="split lab">
        <div className="col">
          <Card title="Your stop and target">
            {field("stop", "Stop price", round(close - 4 * atr), round(close - 0.25 * atr), step)}
            {field("target", "Target price", round(close + 0.25 * atr), round(close + 8 * atr), step)}
            {field("qty", "Shares", 1, Math.max(2, Math.floor((cfg.cash * cfg.risk.max_position_pct) / 100 / close)), 1)}
            {field("shock", "Try a sudden fall on day one, %", 0, 15, 1)}
            <div className="actions"><button disabled={!ok} onClick={keep}>Save as my plan</button><button onClick={() => set(system)}>Back to the system's numbers</button></div>
            {said && <p role="status">{said}</p>}
            <div className="actions"><a className="button" href={`#stock/${encodeURIComponent(s.symbol)}`}>Go to the Fake buy button</a></div>
          </Card>
          <Card title="How it ends"><Bars max={1} rows={[{ label: "target", value: out.pTarget }, { label: "stop", value: out.pStop }, { label: "time up", value: out.pTime }]} format={(x) => `${(100 * x).toFixed(0)}%`} />
            <p className="muted"><Term word="expected value">Average</Term> and <Term word="worst 5%" /> come from {s.paths.length} paths.</p></Card>
        </div>
        <div className="col">
          <Card title="What your numbers change">
            <div className="scroll"><table><thead><tr><th /><th>Yours</th><th>System's</th></tr></thead><tbody>{mine.map(([label, value], i) => <tr key={label}><th>{label}</th><td><b>{value}</b></td><td>{theirs[i][1]}</td></tr>)}</tbody></table></div>
            <p className="muted">The score ({s.score?.toFixed(0) ?? "none"}), the reasons and the market mood do not change: they describe the company and the market, not your stop or target.</p>
          </Card>
          <Card title="Where the price could go"><Fan paths={s.paths} close={close * (1 - v.shock / 100)} stop={ok ? v.stop : system.stop} target={ok ? v.target : system.target} /></Card>
        </div>
      </div>
      <Card full title="Spread of results, and past crashes with the system's plan">
        <div className="halves"><Histogram values={out.results} />
          <div><Bars rows={Object.entries(s.sim.crashes).map(([name, c]: Any) => ({ label: name, value: c.result }))} format={gain} /><p className="muted">Crash figures are losses, not chances.</p></div></div>
      </Card>
      <p className="muted">These chances failed the calibration test: they cannot tell good ideas from bad ones.</p>
    </>
  );
}

/** Your own account first, with the newest figures the computer has sent. */
function withLive(p: Any, live?: Live): Any {
  const newer = live && live.date >= (p.desks[0]?.curve.at(-1)?.date ?? "");
  const desks = p.desks.map((d: Any) => d.desk === "mine" && newer ? { ...d, ...live.mine, waiting: live.mine.requests.filter((r) => r.status === "waiting"), sectors: live.mine.holdings.length ? { "in stocks": live.mine.value - live.mine.cash } : {} }
    : { ...d, holdings: d.holdings.map((h: Any) => live?.prices[h.symbol] && newer ? { ...h, last: live.prices[h.symbol].last, pnl: h.qty * (live.prices[h.symbol].last - h.entry) } : h) });
  return { ...p, desks: [...desks.filter((d: Any) => d.desk === "mine"), ...desks.filter((d: Any) => d.desk !== "mine")] };
}

export function Portfolio() {
  const [desk, set] = useState(0);
  const { live, fresh } = useLive();
  return <Page<Any> name="portfolio">{(published) => {
    const p = withLive(published, live);
    const d = p.desks[desk];
    const last = d.curve.at(-1);
    const peak = d.curve.reduce((acc: number[], c: Any) => [...acc, Math.max(acc.at(-1) ?? d.start, c.value)], []);
    return (
      <>
        <div className="tabs">{p.desks.map((x: Any, i: number) => <button key={x.desk} className={desk === i ? "on" : ""} onClick={() => set(i)}>{DESKS[x.desk] ?? x.desk}</button>)}</div>
        {d.desk === "mine" && <Earnings />}
        <h1><span className={tone(d.value - d.start)}>{gain(d.value - d.start)}</span> · {d.value >= d.start ? "up" : "down"} {Math.abs(100 * (d.value / d.start - 1)).toFixed(2)}% since the start{last?.nifty ? `; Nifty is ${signed(100 * (last.nifty / d.start - 1), "%")}` : ""}.</h1>
        {d.desk !== "mine" && d.charges != null && <p>Before charges {gain(d.value - d.start + d.charges)} · charges {gain(-d.charges)} · after charges {gain(d.value - d.start)}</p>}
        {live && <p className="muted">Prices {fresh ? "live" : "last seen"} at {live.as_of.slice(11, 19)}.</p>}
        <div className="split">
          <Card title="Value against Nifty (₹)"><Lines labels={d.curve.length ? [d.curve[0].date, last.date] : undefined} series={[{ name: "this account", color: "var(--blue)", values: d.curve.map((c: Any) => c.value) }, { name: "Nifty 50", color: "var(--orange)", values: d.curve.map((c: Any) => c.nifty) }]} /></Card>
          <Card title={<><Term word="drawdown">Fall from the peak</Term> (%)</>}><Lines series={[{ name: "drawdown", color: "var(--red)", values: d.curve.map((c: Any, i: number) => 100 * (c.value / peak[i] - 1)) }]} /></Card>
        </div>
        <div className="stackpage">
          <Card full title="Where the money is (25% limit a sector)">
            <div className="halves"><Donut parts={[...Object.entries(d.sectors).map(([name, value]) => ({ name, value: value as number })), { name: "cash", value: d.cash }]} />
              <Bars max={d.value} rows={[...d.holdings].sort((a: Any, b: Any) => b.qty * b.last - a.qty * a.last).map((h: Any) => ({ label: h.symbol, value: h.qty * h.last }))} format={rupees} /></div>
          </Card>
          <Card full title="Holdings">{d.holdings.length ? <div className="positions">{d.holdings.map((h: Any) => (
            <div className="position" key={h.symbol}>
              <div className="head"><span><b>{stockLink(h.symbol)}</b> <TermTag term={h.term} /></span>{d.desk === "mine" && <SellButton symbol={h.symbol} />}</div>
              <dl>
                <div><dt>Shares</dt><dd>{h.qty}</dd></div>
                <div><dt>Bought at</dt><dd>{h.entry.toFixed(2)}</dd></div>
                <div><dt>Now</dt><dd>{h.last.toFixed(2)}</dd></div>
                <div><dt>Result</dt><dd className={tone(h.pnl)}>{gain(h.pnl)}<small>{signed(100 * (h.last / h.entry - 1), "%", 2)}</small></dd></div>
                <div><dt>Invested</dt><dd>{rupees(h.qty * h.entry)}</dd></div>
                <div><dt>Stop</dt><dd>{h.stop ? h.stop.toFixed(2) : "none"}</dd></div>
                <div><dt>Target</dt><dd>{h.target ? h.target.toFixed(2) : "none"}</dd></div>
                <div><dt>At target</dt><dd>{h.target ? <>{gain(h.qty * (h.target - h.entry))}<small>{signed(100 * (h.target / h.entry - 1), "%", 1)}</small></> : "none"}</dd></div>
              </dl>
              {d.desk === "mine" && <KeepSwitch h={h} />}
              <Industry symbol={h.symbol} />
              <Tech symbol={h.symbol} />
            </div>))}</div> : <p className="muted">Nothing held. Orders waiting for the next open: {d.waiting.length}.</p>}</Card>
          {d.desk === "mine" && <Card full title="Your fake orders"><div className="rows2"><MyOrders processed={d.requests ?? []} /></div></Card>}
          {p.correlation.matrix.length > 0 && <Card full title="Do the holdings move together? (1 = always)"><Heat {...p.correlation} /></Card>}
        </div>
      </>
    );
  }}</Page>;
}

function MyOrders({ processed }: { processed: Any[] }) {
  const { data, error } = useLoad(fakeOrders, "fake-orders");
  const { cancelled, cancel } = useCancels();
  const seen = processed.map((r) => new Date(`${r.created_at}Z`).getTime());
  const pending = (data ?? []).filter((o) => !seen.some((t) => Math.abs(t - new Date(o.created_at!).getTime()) < 1500));
  return (
    <>
      {error && <p className="notice">{error}</p>}
      {pending.filter((o) => o.side !== "chart" && o.side !== "cancel" && !(o.side === "buy" && cancelled(o.symbol, o.created_at))).map((o, i) => <div className="row" key={i}><span>{o.side} {o.qty ?? ""} {stockLink(o.symbol)} <TermTag term={o.term} /><br /><span className="muted">sent, not yet picked up by your computer</span></span>{o.side === "buy" && <button className="small" onClick={() => cancel(o.symbol)}>Cancel</button>}</div>)}
      {processed.filter((r) => r.side !== "cancel").map((r) => (r.status === "waiting" && cancelled(r.symbol, r.created_at) ? { ...r, status: "cancelled", note: "cancelled by you" } : r)).map((r, i) => <div className="row" key={`p${i}`}><span>{r.side} {r.qty ?? ""} {stockLink(r.symbol)} <TermTag term={r.term} /><br /><span className="muted">{r.status === "waiting" && r.entry ? `waiting for ${price(r.entry)}` : r.status}{r.note ? `: ${r.note}` : ""}</span></span>
        {r.status === "waiting" && <button className="small" onClick={() => cancel(r.symbol)}>Cancel</button>}</div>)}
      {!pending.length && !processed.length && <p className="muted">None yet. Open a stock from Desks and press Fake buy.</p>}
    </>
  );
}

/** What was read from each uploaded report, figure by figure, with the page it came from. */
function ReportReads() {
  const { data, reload } = useLoad(() => doc<Any>("report_reads"), "report_reads");
  const [said, say] = useState<Record<string, string>>({});
  useEffect(() => { const t = setInterval(reload, 30000); return () => clearInterval(t); });
  const older = (x: Any, file?: File) => {
    if (!file) return;
    const name = `${x.symbol}-FY${x.year - 3}.pdf`;
    say((s) => ({ ...s, [x.file]: "Uploading…" }));
    uploadReport(name, file).then(() => say((s) => ({ ...s, [x.file]: "Uploaded. It is read within about 15 minutes." })), (e: Error) => say((s) => ({ ...s, [x.file]: e.message })));
  };
  return (
    <>
      {(data?.reads ?? []).map((x: Any) => (
        <Card key={x.file} title={`${x.symbol}: report for year ending March ${x.year}`}>
          <p className="muted">{x.status === "reading" ? "Claude is reading it now." : x.status === "failed" ? `Could not be read: ${x.error}` : `Read ${new Date(x.at).toLocaleString("en-IN", { day: "numeric", month: "short", hour: "numeric", minute: "2-digit" })}. Money figures are in ${x.unit || "an unconfirmed unit"}.`}</p>
          {x.figures.length > 0 && <table className="reads"><thead><tr><th>Figure</th><th>Year</th><th>Value</th><th>Page</th></tr></thead>
            <tbody>{x.figures.map((f: Any) => <tr key={f.label + f.year}><td>{f.label}</td><td>{f.year}</td><td>{f.value.toLocaleString("en-IN")}</td><td>{f.page}</td></tr>)}</tbody></table>}
          {x.ratios.map((r: Any) => <div className="row" key={r.label}><span>{r.label}</span><b>{r.value}</b></div>)}
          {x.missing.length > 0 && <p className="muted">Still unknown: {x.missing.join(", ")}.</p>}
          {x.refused.length > 0 && <p className="muted">Left out after checking: {x.refused.join("; ")}.</p>}
          {x.missing.some((m: string) => m.includes("growth")) && <>
            <p className="muted">{said[x.file] ?? `For 3-year growth, upload the report for the year ending March ${x.year - 3}.`}</p>
            <label className="button">Upload {x.year - 3} report<input type="file" accept="application/pdf,.pdf" hidden onChange={(e) => { older(x, e.target.files?.[0]); e.target.value = ""; }} /></label>
          </>}
        </Card>
      ))}
    </>
  );
}

function ReportUploads({ rows }: { rows: Any[] }) {
  const { data, error, reload } = useLoad(uploadedReports, "reports");
  const [said, say] = useState<Record<string, string>>({});
  const send = (name: string, file?: File) => {
    if (!file) return;
    say((x) => ({ ...x, [name]: "Uploading…" }));
    uploadReport(name, file).then(() => { say((x) => ({ ...x, [name]: "Uploaded." })); reload(); }, (e: Error) => say((x) => ({ ...x, [name]: e.message })));
  };
  return (
    <Card title={`Annual reports needed (${rows.length})`}>
      <p className="muted">Get each PDF from the company's investor page or bseindia.com, then upload it here. The name is set for you. Up to 50 MB.</p>
      {error && <p className="notice">{error}</p>}
      <div className="rows2">{rows.map((r) => (
        <div className="row" key={r.symbol}>
          <span><b>{r.name}</b><br /><span className="muted">{r.symbol}, year ending March {r.year}: {said[r.file] ?? (data?.includes(r.file) ? "uploaded; it is read within about 15 minutes while your computer is on" : r.status)}</span></span>
          <label className="button">{data?.includes(r.file) ? "Replace PDF" : "Upload PDF"}<input type="file" accept="application/pdf,.pdf" hidden onChange={(e) => { send(r.file, e.target.files?.[0]); e.target.value = ""; }} /></label>
        </div>
      ))}</div>
    </Card>
  );
}

const TERMS = [["intraday", "Intraday (same day)"], ["swing", "Swing (days to weeks)"], ["long", "Long term (months)"], ["yours", "Yours"]];

const verdict = (r: Any) => !r.test ? (r.earlier ?? "Not tested on past prices yet.")
  : r.test.passes === true ? "Passed the test on past prices."
    : r.test.passes === false ? `Failed the test on past prices: ${r.test.failed.join("; ")}.`
      : `Too little history to judge. Replay: ${r.test.note}`;

export function Strategies({ name }: { name?: string }) {
  return <Page<Any> name="strategies">{(d) => {
    const row = d.rows.find((r: Any) => r.key === name);
    if (row) return <Strategy r={row} />;
    const traded = d.rows.filter((r: Any) => r.trades || r.open);
    const up = traded.filter((r: Any) => r.change > 0).length;
    return (
      <>
        <h1>{traded.length ? `${up} of ${traded.length} strategies that have traded are making money.` : "No strategy has traded yet."}</h1>
        <p className="muted">Each has its own fake ₹5 lakh. A few weeks of results can be luck.</p>
        {TERMS.map(([term, title]) => (
          <Card wide key={term} title={title}>
            {d.rows.filter((r: Any) => r.term === term).map((r: Any) => (
              <div className="row" key={r.key}>
                <span><a href={`#strategies/${r.key}`}><b>{r.name}</b></a><br />
                  <span className="muted">{r.trades} closed{r.trades ? `, ${Math.round(100 * r.wins / r.trades)}% won` : ""}{r.open ? `, ${r.open} held` : ""}{r.nifty == null ? "" : `. Nifty ${signed(r.nifty, "%")}`}{r.key === "mine" ? "" : `. Past test: ${r.test?.passes === true ? "passed" : r.test?.passes === false ? "failed" : "not proven"}`}</span></span>
                <b className={tone(r.change)}>{r.trades || r.open ? `${gain(r.value - 500000)} (${signed(r.change, "%")})` : "no trades"}</b>
              </div>
            ))}
          </Card>
        ))}
      </>
    );
  }}</Page>;
}

function Strategy({ r }: { r: Any }) {
  const { live } = useLive();
  const holdings = r.holdings.map((h: Any) => live?.prices[h.symbol] ? { ...h, last: live.prices[h.symbol].last, pnl: h.qty * (live.prices[h.symbol].last - h.entry) } : h);
  return (
    <>
      <p><a href="#strategies">All strategies</a></p>
      <h1>{r.name}: {r.trades || r.open ? `${r.change >= 0 ? "up" : "down"} ${Math.abs(r.change).toFixed(1)}%` : "no trades yet"}.</h1>
      <p className="muted">{r.says}</p>
      <div className="stackpage">
        <Card full title="Rules"><ul className="facts">{(r.rules ?? []).map((line: string) => <li key={line}>{line}</li>)}</ul></Card>
        <Card title="Past test"><p>{verdict(r)}</p>{r.test?.halves?.map((h: Any) => <p key={h.from} className="muted">{h.from} to {h.to}: {signed(h.per_year, "%")} a year. Nifty {signed(h.nifty, "%")}, picking at random {signed(h.pool, "%")}.</p>)}{r.test?.worst_fall != null && <p className="muted">Worst fall {r.test.worst_fall.toFixed(0)}%. {r.test.trades} trades, {r.test.win_pct.toFixed(0)}% won.</p>}</Card>
        <Card title="Fake account now"><p>Worth {rupees(r.value)}. {r.trades} closed trades, {r.wins} won.{r.charges ? ` Charges ${rupees(r.charges)}.` : ""}</p></Card>
        <Card wide title="Value (₹)"><Lines labels={r.curve.length ? [r.curve[0].date, r.curve.at(-1).date] : undefined} series={[{ name: r.name, color: "var(--blue)", values: r.curve.map((c: Any) => c.value) }, { name: "Nifty 50", color: "var(--orange)", values: r.curve.map((c: Any) => c.nifty) }]} /></Card>
        <Card wide title="Holdings">{holdings.length ? <div className="scroll"><table className="holdings"><thead><tr><th>Stock</th><th>Shares</th><th>Bought at</th><th>Now</th><th>Stop</th><th>Target</th><th>Result</th></tr></thead><tbody>{holdings.map((h: Any) => <tr key={h.symbol}><td>{stockLink(h.symbol)}</td><td data-label="Shares">{h.qty}</td><td data-label="Bought at">{h.entry.toFixed(2)}</td><td data-label="Now">{h.last.toFixed(2)}</td><td data-label="Stop">{h.stop ? h.stop.toFixed(2) : "none"}</td><td data-label="Target">{h.target ? `${h.target.toFixed(2)} (${rupees(h.qty * (h.target - h.entry))})` : "none"}</td><td data-label="Result">{gain(h.pnl)}</td></tr>)}</tbody></table></div> : <p className="muted">Nothing held.</p>}</Card>
        <Card wide title="Closed trades">{r.closed.length ? <div className="scroll"><table><thead><tr><th>Stock</th><th>Sold</th><th>Why</th><th>Result</th></tr></thead><tbody>{[...r.closed].reverse().map((t: Any, i: number) => <tr key={i}><td>{stockLink(t.symbol)}</td><td>{t.exit_day}</td><td>{t.why}</td><td>{gain(t.pnl)}</td></tr>)}</tbody></table></div> : <p className="muted">None yet.</p>}</Card>
      </div>
    </>
  );
}

export function Journal() {
  const { data, error, reload } = useLoad(journal, "journal");
  const [symbol, set] = useState("");
  return (
    <>
      <h1>{data ? `${data.length} decisions recorded.` : "Your decisions."}</h1>
      <Card write title="New note"><input placeholder="Stock symbol" value={symbol} onChange={(e) => set(e.target.value.toUpperCase())} maxLength={40} />{symbol ? <Decide symbol={symbol} after={reload} /> : <p className="muted">Type a symbol first.</p>}</Card>
      {(error || !!data?.length) && <Card>{error && <p className="notice">{error}</p>}{data?.map((n, i) => <p key={i}><span className="muted">{n.created_at?.slice(0, 10)}</span> {stockLink(n.symbol)} · {n.decision === "note" ? "note" : `would ${n.decision}`} {n.note}</p>)}</Card>}
    </>
  );
}

/** What the trade log says so far. */
function Learning({ l }: { l: Any }) {
  const pct = (v: number | null) => (v == null ? "–" : signed(v, "%", 1));
  return (
    <>
      <Card wide title="Trade log: what has happened">
        <p><b>{l.enough ? `${l.closed} closed trades logged.` : `Too few closed trades to conclude anything: ${l.closed} of ${l.need}.`}</b></p>
        {l.desks.map((d: Any) => <div className="row" key={d.desk}><span><b>{DESKS[d.desk] && d.desk !== "mine" ? DESKS[d.desk] : d.name}</b><br /><span className="muted">{d.closed} closed, {d.open} open{d.closed ? ` · ${d.won_pct.toFixed(0)}% won · average ${pct(d.avg_pct)} · went up ${pct(d.best_pct)} and down ${pct(d.worst_pct)} on average` : ""}</span></span><span className={tone(d.total)}>{d.closed ? gain(d.total) : ""}</span></div>)}
        {!l.desks.length && <p className="muted">Nothing logged yet. The morning run writes it.</p>}
        <p className="muted">Skipped buys: {l.skipped.followed ? `${l.skipped.followed} followed for 20 days, average ${pct(l.skipped.avg_pct)}` : "none followed for 20 days yet"}{l.skipped.waiting ? `, ${l.skipped.waiting} still being followed` : ""}.</p>
      </Card>
      {!!l.groups.length && <Card wide title="By what the chart showed at the buy">
        {l.groups.map((g: Any) => <div className="row" key={g.tag}><span><b>With {g.words}</b><br /><span className="muted">{g.with.closed} trades, average {pct(g.with.avg_pct)}; without it {g.without.closed} trades, {pct(g.without.avg_pct)}</span></span><span className="tag">{g.enough ? "enough" : "too few"}</span></div>)}
      </Card>}
      <Card wide title="Ideas to improve (nothing changes without your yes)">
        {l.ideas.map((i: Any) => <div className="row" key={i.tag}><span><b>{i.text}</b><br /><span className="muted">{i.log}. {i.past ? `Past prices: ${i.past.text}. ${i.past.better ? "Better in both periods." : "Not better in both periods."}` : "Not yet tested on past prices."}</span></span></div>)}
        {!l.ideas.length && <p className="muted">None yet. An idea appears only when there are {l.need} trades with and without something, and they differ.</p>}
      </Card>
    </>
  );
}

export function Performance() {
  return <Page<Any> name="performance">{(p) => {
    const done = p.trades.length;
    const bins = [0, 0.1, 0.2, 0.3, 0.4, 0.5].map((low) => {
      const inside = p.forecasts.filter((f: Any) => f.p_target >= low && f.p_target < (low === 0.5 ? 1.01 : low + 0.1));
      return { low, n: inside.length, happened: inside.filter((f: Any) => f.why === "target").length };
    }).filter((b) => b.n);
    return (
      <>
        <h1>{done < 100 ? `Too few trades to judge: ${done} of 100.` : `${done} closed trades, ${gain(p.trades.reduce((a: number, t: Any) => a + t.pnl, 0))} in all.`}</h1>
        <div className="packed">
          {p.learning && <Learning l={p.learning} />}
          <Card title="Predicted against actual (target reached)">{bins.length ? <Bars max={1} rows={bins.map((b) => ({ label: `said ${100 * b.low}–${100 * b.low + 10}% (${b.n})`, value: b.happened / b.n }))} format={(v) => `${(100 * v).toFixed(0)}% happened`} /> : <p className="muted">No closed trade with a forecast yet.</p>}</Card>
          <Card title="Result by desk"><Bars rows={[...new Set(p.trades.map((t: Any) => t.desk))].map((d: Any) => ({ label: d, value: p.trades.filter((t: Any) => t.desk === d).reduce((a: number, t: Any) => a + t.pnl, 0) }))} format={gain} />{!p.trades.length && <p className="muted">No closed trades yet.</p>}</Card>
          <Card title="Spread of trade results"><Histogram values={p.trades.map((t: Any) => t.pnl)} />{done < 2 && <p className="muted">Needs two trades.</p>}</Card>
          {p.reports.calibration && <Card wide title={<Term word="calibration">Calibration on past signals</Term>}><pre>{p.reports.calibration}</pre></Card>}
          {p.reports.backtest && <Card wide title="Back-test of the swing rules"><pre>{p.reports.backtest}</pre></Card>}
        </div>
      </>
    );
  }}</Page>;
}

export function Health() {
  return <Page<Any> name="health">{(h) => {
    const bad = h.sources.filter((s: Any) => s.status !== "ok");
    return (
      <>
        <h1>{bad.length ? `All sources are fresh except ${bad.map((s: Any) => s.name).join(", ")}.` : "All sources are fresh."}</h1>
        {h.reports?.length > 0 && <ReportUploads rows={h.reports} />}
        <ReportReads />
        <Card title="Data sources">{h.sources.map((s: Any) => <div className="row" key={s.name}><span><b>{s.name}</b><br /><span className="muted">{s.message}</span></span><span className="right">{s.status === "ok" ? "✓ ok" : `⚠ ${s.status}`}<br /><span className="muted">{s.updated?.slice(0, 10) ?? "never"}</span></span></div>)}</Card>
      </>
    );
  }}</Page>;
}

function Notifications({ publicKey }: { publicKey: string }) {
  const [said, say] = useState("");
  return (
    <Card write title="Phone notifications">
      <button onClick={() => { say("Turning on…"); turnOnNotifications(publicKey).then(() => say("On for this device. Alerts come from your computer when it runs."), (e: Error) => say(e.message)); }}>Turn on notifications on this device</button>
      <p className="muted">{said || "Morning ideas, fake buys and sales, and a warning when a holding reaches its stop or target."}</p>
    </Card>
  );
}

export function Settings() {
  const { data: paused, error, reload } = useLoad(isPaused, "paused");
  const [said, say] = useState("");
  const flip = () => setPaused(!paused).then(() => { say(""); reload(); }, (e: Error) => say(e.message));
  return (
    <>
      <h1>{paused === undefined ? "Settings" : paused ? "New signals are paused." : "New signals are on."}</h1>
      <Card write title={<Term word="kill switch">Kill switch</Term>}>{paused !== undefined && <button className={paused ? "" : "danger"} onClick={flip}>{paused ? "Turn new signals back on" : "Pause all new signals"}</button>}<p className="muted">{error || said || "Takes effect at the next run. Holdings keep their stops and targets."}</p></Card>
      <Page<Any> name="settings">{(s) => <Notifications publicKey={s.push_key} />}</Page>
      <Page<Any> name="settings">{(s) => <Card title="Limits (change them in config/rules.yaml)"><ul className="facts"><li>Fake money per desk: {rupees(s.risk.starting_cash_per_desk)}</li><li>At most {s.risk.max_position_pct}% in one stock, {s.risk.max_sector_pct}% in one sector</li><li>Swing: {s.desks.swing.risk_per_trade_pct}% risk a trade, {s.desks.swing.max_open_positions} holdings</li><li>Intraday: {s.desks.intraday.risk_per_trade_pct}% risk, {s.desks.intraday.max_open_positions} at once, out by {s.desks.intraday.exit_at}</li><li>Rules version {s.version}</li></ul></Card>}</Page>
      <Card title="Glossary"><div className="glossary">{Object.entries(GLOSSARY).map(([word, text]) => <details key={word}><summary>{word}</summary><p>{text}</p></details>)}</div></Card>
      <p className="muted">Data is for personal use. This system never places real orders and is not advice.</p>
    </>
  );
}
