// Small hand-drawn charts. Every one has words or signs as well as colour.
import { useEffect, useRef, useState } from "react";
import { CandlestickSeries, ColorType, createChart, createSeriesMarkers, HistogramSeries, LineSeries } from "lightweight-charts";

export const BLUE = "var(--blue)", RED = "var(--red)", AQUA = "var(--aqua)", MUTED = "var(--muted)";
export const SERIES = ["var(--blue)", "var(--orange)", "var(--aqua)", "var(--yellow)", "var(--violet)", "var(--magenta)", "var(--green)", "var(--red)"];

export const rupees = (v: number | null | undefined) =>
  v == null ? "not known" : `₹${Math.round(v).toLocaleString("en-IN")}`;
export const signed = (v: number | null | undefined, unit = "", digits = 1) =>
  v == null ? "not known" : `${v > 0 ? "+" : ""}${v.toFixed(digits)}${unit}`;
export const gain = (v: number) => `${v > 0 ? "+" : v < 0 ? "−" : ""}₹${Math.abs(Math.round(v)).toLocaleString("en-IN")}`;

export function Bars({ rows, max, format }: { rows: { label: string; value: number | null; note?: string }[]; max?: number; format?: (v: number) => string }) {
  const top = max ?? Math.max(1e-9, ...rows.map((r) => Math.abs(r.value ?? 0)));
  return (
    <div className="bars">
      {rows.map((r) => (
        <div className="bar-row" key={r.label} title={r.note}>
          <span className="bar-label">{r.label}</span>
          <span className="bar-track">
            {r.value != null && <span className="bar-fill" style={{ width: `${Math.min(100, (100 * Math.abs(r.value)) / top)}%`, background: r.value < 0 ? RED : BLUE }} />}
          </span>
          <span className="bar-value">{r.value == null ? "no data" : format ? format(r.value) : r.value.toFixed(0)}</span>
        </div>
      ))}
    </div>
  );
}

export function Dial({ mood }: { mood: string | null }) {
  const steps = ["panic", "down", "sideways", "up"];
  const at = mood ? steps.indexOf(mood) : -1;
  const angle = Math.PI * (1 - (at + 0.5) / 4);
  const point = (a: number, r: number) => `${100 + r * Math.cos(a)},${100 - r * Math.sin(a)}`;
  return (
    <svg viewBox="0 0 200 128" className="dial" role="img" aria-label={`Market mood: ${mood ?? "unknown"}`}>
      {steps.map((s, i) => {
        const a = Math.PI * (1 - i / 4) - 0.015, b = Math.PI * (1 - (i + 1) / 4) + 0.015;
        return <path key={s} d={`M${point(a, 80)} A80,80 0 0 1 ${point(b, 80)}`} fill="none" strokeWidth="18"
          stroke={["var(--red)", "var(--orange)", "var(--muted)", "var(--aqua)"][i]} opacity={i === at ? 1 : 0.25} />;
      })}
      {at >= 0 && <path d={`M100,100 L${point(angle, 66)}`} stroke="var(--ink)" strokeWidth="4" strokeLinecap="round" />}
      <circle cx="100" cy="100" r="6" fill="var(--ink)" />
      <text x="100" y="124" textAnchor="middle" fill="var(--ink)" fontSize="16" fontWeight="600">{mood ? mood.toUpperCase() : "UNKNOWN"}</text>
    </svg>
  );
}

export function Lines({ series, height = 180, labels }: { series: { name: string; values: (number | null)[]; color: string }[]; height?: number; labels?: [string, string] }) {
  const all = series.flatMap((s) => s.values).filter((v): v is number => v != null);
  if (Math.max(0, ...series.map((s) => s.values.filter((v) => v != null).length)) < 2) return <p className="muted">Not enough history to draw yet.</p>;
  const low = Math.min(...all), high = Math.max(...all), span = high - low || 1;
  const path = (values: (number | null)[]) => values.map((v, i) => v == null ? "" :
    `${i && values[i - 1] != null ? "L" : "M"}${(600 * i) / Math.max(1, values.length - 1)},${height - 8 - ((height - 16) * (v - low)) / span}`).join("");
  return (
    <figure>
      <svg viewBox={`0 0 600 ${height}`} preserveAspectRatio="none" style={{ width: "100%", height }} role="img" aria-label={series.map((s) => s.name).join(", ")}>
        <line x1="0" x2="600" y1={height - 1} y2={height - 1} stroke="var(--grid)" />
        {series.map((s) => <path key={s.name} d={path(s.values)} fill="none" stroke={s.color} strokeWidth="2" vectorEffect="non-scaling-stroke" />)}
      </svg>
      <figcaption>
        {series.length > 1 && series.map((s) => <span key={s.name}><i style={{ background: s.color }} />{s.name}</span>)}
        {labels && <span className="muted">{labels[0]} to {labels[1]}</span>}
        <span className="muted">range {low.toLocaleString("en-IN", { maximumFractionDigits: 2 })} to {high.toLocaleString("en-IN", { maximumFractionDigits: 2 })}</span>
      </figcaption>
    </figure>
  );
}

export function Radar({ rows }: { rows: { name: string; score: number | null }[] }) {
  const n = rows.length;
  if (n < 3) return null;
  const at = (i: number, r: number) => [150 + r * Math.sin((2 * Math.PI * i) / n), 130 - r * Math.cos((2 * Math.PI * i) / n)];
  const known = rows.map((r, i) => at(i, (95 * (r.score ?? 0)) / 100).join(",")).join(" ");
  return (
    <svg viewBox="-55 0 410 262" className="radar" role="img" aria-label="Score by layer">
      {[25, 50, 75, 100].map((p) => <polygon key={p} points={rows.map((_, i) => at(i, (95 * p) / 100).join(",")).join(" ")} fill="none" stroke="var(--grid)" />)}
      <polygon points={known} fill="var(--blue)" fillOpacity="0.18" stroke="var(--blue)" strokeWidth="2" />
      {rows.map((r, i) => {
        const [x, y] = at(i, 112);
        return <text key={r.name} x={x} y={y} fontSize="10" textAnchor={x > 160 ? "start" : x < 140 ? "end" : "middle"} fill={r.score == null ? "var(--muted)" : "var(--ink)"}>{r.name.replace("_", " ")}{r.score == null ? " (none)" : ""}</text>;
      })}
    </svg>
  );
}

export function Fan({ paths, close, stop, target }: { paths: number[][][]; close: number; stop: number; target: number }) {
  const days = paths[0]?.length ?? 0;
  if (!days) return null;
  const at = (day: number, q: number) => {
    const v = paths.map((p) => p[day][3] * close).sort((a, b) => a - b);
    return v[Math.floor(q * (v.length - 1))];
  };
  const q = [0.05, 0.25, 0.5, 0.75, 0.95].map((level) => [close, ...Array.from({ length: days }, (_, d) => at(d, level))]);
  const low = Math.min(stop, ...q[0]), high = Math.max(target, ...q[4]);
  const y = (v: number) => 190 - (180 * (v - low)) / (high - low || 1), x = (i: number) => (540 * i) / days;
  const band = (a: number, b: number) => `M${q[a].map((v, i) => `${x(i)},${y(v)}`).join("L")}L${q[b].map((v, i) => `${x(i)},${y(v)}`).reverse().join("L")}Z`;
  return (
    <svg viewBox="0 0 600 200" style={{ width: "100%" }} role="img" aria-label="Range of simulated prices">
      <path d={band(0, 4)} fill="var(--blue)" opacity="0.14" /><path d={band(1, 3)} fill="var(--blue)" opacity="0.24" />
      <path d={`M${q[2].map((v, i) => `${x(i)},${y(v)}`).join("L")}`} fill="none" stroke="var(--blue)" strokeWidth="2" />
      {[["target", target, "var(--aqua)"], ["stop", stop, "var(--red)"]].map(([name, v, c]) => (
        <g key={name as string}><line x1="0" x2="540" y1={y(v as number)} y2={y(v as number)} stroke={c as string} strokeDasharray="6 4" />
          <text x="545" y={y(v as number) + 4} fontSize="11" fill="var(--ink)">{name as string}</text></g>
      ))}
    </svg>
  );
}

export function Histogram({ values }: { values: number[] }) {
  if (values.length < 2) return null;
  const low = Math.min(...values), high = Math.max(...values), bins = 24, step = (high - low) / bins || 1;
  const counts = Array.from({ length: bins }, () => 0);
  values.forEach((v) => counts[Math.min(bins - 1, Math.floor((v - low) / step))]++);
  const top = Math.max(...counts);
  return (
    <figure>
      <svg viewBox="0 0 600 140" preserveAspectRatio="none" style={{ width: "100%", height: 140 }} role="img" aria-label="Spread of results">
        {counts.map((c, i) => <rect key={i} x={i * 25 + 1} y={140 - (132 * c) / top} width="23" height={(132 * c) / top} rx="3" fill={low + (i + 0.5) * step < 0 ? "var(--red)" : "var(--blue)"}>
          <title>{`${gain(low + i * step)} to ${gain(low + (i + 1) * step)}: ${c} paths`}</title></rect>)}
      </svg>
      <figcaption><span>{gain(low)}</span><span className="muted">worst on the left, best on the right</span><span>{gain(high)}</span></figcaption>
    </figure>
  );
}

export function Quadrant({ rows }: { rows: { name: string; strength: number; momentum: number; n?: number }[] }) {
  if (!rows.length) return <p className="muted">No sectors stored yet.</p>;
  const sx = Math.max(1, ...rows.map((r) => Math.abs(r.strength))), sy = Math.max(1, ...rows.map((r) => Math.abs(r.momentum)));
  return (
    <svg viewBox="0 0 400 300" style={{ width: "100%" }} role="img" aria-label="Sector strength and momentum">
      <line x1="200" x2="200" y1="10" y2="290" stroke="var(--grid)" /><line x1="10" x2="390" y1="150" y2="150" stroke="var(--grid)" />
      {[["leading", 388, 20, "end"], ["improving", 12, 20, "start"], ["lagging", 12, 286, "start"], ["weakening", 388, 286, "end"]].map(([t, x, y, a]) =>
        <text key={t as string} x={x as number} y={y as number} textAnchor={a as "end"} fontSize="11" fill="var(--muted)">{t as string}</text>)}
      {rows.map((r) => {
        const x = 200 + (150 * r.strength) / sx, y = 150 - (120 * r.momentum) / sy;
        return <a key={r.name} href={`#industry/${encodeURIComponent(r.name)}`}><circle cx={x} cy={y} r="9" fill="var(--blue)" stroke="var(--surface)" strokeWidth="1.5"><title>{`${r.name}: 3 months ${signed(r.strength, "%")}, change ${signed(r.momentum, "%")}`}</title></circle>
          <text x={x} y={y + 3.5} textAnchor="middle" fontSize="10" fontWeight="700" fill="var(--on-accent)">{r.n ?? ""}</text></a>;
      })}
    </svg>
  );
}

export function Donut({ parts }: { parts: { name: string; value: number }[] }) {
  const total = parts.reduce((a, p) => a + p.value, 0);
  if (!total) return <p className="muted">Nothing held yet.</p>;
  let start = 0;
  const point = (f: number, r: number) => `${60 + r * Math.sin(2 * Math.PI * f)},${60 - r * Math.cos(2 * Math.PI * f)}`;
  return (
    <div className="donut">
      <svg viewBox="0 0 120 120" role="img" aria-label="Allocation">
        {parts.map((p, i) => {
          const share = Math.min(p.value / total, 0.9999), a = start + 0.004, b = start + share - 0.004;
          start += share;
          return b > a ? <path key={p.name} d={`M${point(a, 48)} A48,48 0 ${share > 0.5 ? 1 : 0} 1 ${point(b, 48)}`} fill="none" strokeWidth="18" stroke={p.name === "cash" ? "var(--grid)" : SERIES[i % SERIES.length]} /> : null;
        })}
      </svg>
      <ul>{parts.map((p, i) => <li key={p.name}><i style={{ background: p.name === "cash" ? "var(--grid)" : SERIES[i % SERIES.length] }} />{p.name} {((100 * p.value) / total).toFixed(0)}%</li>)}</ul>
    </div>
  );
}

export function Heat({ symbols, matrix }: { symbols: string[]; matrix: number[][] }) {
  return (
    <div className="scroll">
      <table className="heat">
        <thead><tr><th />{symbols.map((s) => <th key={s}>{s.slice(0, 6)}</th>)}</tr></thead>
        <tbody>{matrix.map((row, i) => <tr key={symbols[i]}><th>{symbols[i]}</th>{row.map((v, j) =>
          <td key={j} style={{ background: `color-mix(in srgb, ${v < 0 ? "var(--red)" : "var(--blue)"} ${Math.round(Math.abs(v) * 42)}%, transparent)` }}>{v.toFixed(1)}</td>)}</tr>)}</tbody>
      </table>
    </div>
  );
}

export type Level = { price: number; title: string; color: string };
export type Shape = { name: string; side: "up" | "down"; status: string; level: number; stop: number; target: number; points: [string | number, number][] };

export type Signal = { name: string; side: string; time: string | number };

const title = (name: string) => name[0].toUpperCase() + name.slice(1);

/** Candles with the levels and patterns. No words are drawn over the candles: they are in the key underneath. */
export function Candles({ bars, levels, days, today, shapes, signals, focus, setFocus, bought }: { bought?: { time: string | number; price: number }[]; shapes?: Shape[]; signals?: Signal[]; focus?: string; setFocus?: (name?: string) => void; bars: [string | number, number, number, number, number, number][]; levels: Level[]; days: number; today?: { time: string; open: number; high: number; low: number; close: number } }) {
  const box = useRef<HTMLDivElement>(null);
  const series = useRef<any>(null);
  const timed = typeof bars[0]?.[0] === "number";
  // the chart is drawn in fixed colours, so it is drawn again when Light / dark is pressed
  const [theme, setTheme] = useState(document.documentElement.dataset.theme);
  useEffect(() => {
    const watch = new MutationObserver(() => setTheme(document.documentElement.dataset.theme));
    watch.observe(document.documentElement, { attributeFilter: ["data-theme"] });
    return () => watch.disconnect();
  }, []);
  const [bollinger, setBollinger] = useState(() => localStorage.getItem("bollinger") !== "off");
  const [envelope, setEnvelope] = useState(() => localStorage.getItem("envelope") !== "off");
  const pct = timed ? 1 : 3; // the envelope width the past test used on minute and daily candles
  // the chart is built once; new candles, lines and patterns are fed in without rebuilding, so zoom and scroll stay put
  useEffect(() => {
    if (!box.current) return;
    const css = getComputedStyle(document.documentElement), v = (n: string) => css.getPropertyValue(n).trim();
    const chart = createChart(box.current, {
      autoSize: true, layout: { background: { type: ColorType.Solid, color: "transparent" }, textColor: v("--ink") },
      grid: { vertLines: { color: v("--grid") }, horzLines: { color: v("--grid") } }, timeScale: { borderColor: v("--grid"), timeVisible: timed, secondsVisible: false },
    });
    const candles = chart.addSeries(CandlestickSeries, { upColor: v("--up"), borderUpColor: v("--up"), wickUpColor: v("--up"), downColor: v("--down"), borderDownColor: v("--down"), wickDownColor: v("--down") });
    const average = chart.addSeries(LineSeries, { color: v("--orange"), lineWidth: 2, priceLineVisible: false, lastValueVisible: false, crosshairMarkerVisible: false });
    const band = (color: string, style: number) => chart.addSeries(LineSeries, { color, lineWidth: 1, lineStyle: style, priceLineVisible: false, lastValueVisible: false, crosshairMarkerVisible: false });
    const bands = [band(v("--blue"), 0), band(v("--blue"), 0), band(v("--muted"), 3), band(v("--muted"), 3)];
    const volume = chart.addSeries(HistogramSeries, { priceScaleId: "volume", color: v("--grid"), priceLineVisible: false, lastValueVisible: false });
    chart.priceScale("volume").applyOptions({ scaleMargins: { top: 0.82, bottom: 0 } });
    series.current = { chart, candles, average, volume, bands, markers: createSeriesMarkers(candles, []), ranged: 0, drawn: [], lines: [], focused: undefined };
    return () => { series.current = null; chart.remove(); };
  }, [timed, theme]);
  useEffect(() => {
    const s = series.current;
    if (!s) return;
    const css = getComputedStyle(document.documentElement), v = (n: string) => css.getPropertyValue(n).trim();
    const scale = s.chart.timeScale();
    const kept = s.ranged && scale.scrollPosition() < 1.5 ? scale.getVisibleRange() : null; // you have scrolled back
    s.candles.setData(bars.map(([time, open, high, low, close]) => ({ time: time as any, open, high, low, close })));
    s.average.setData(bars.slice(19).map((b, i) => ({ time: b[0] as any, value: bars.slice(i, i + 20).reduce((a, x) => a + x[4], 0) / 20 })));
    const closes = bars.map((b) => b[4]);
    const edges = (k: number) => {
      const recent = closes.slice(k - 19, k + 1), middle = recent.reduce((a, x) => a + x, 0) / 20;
      const spread = 2 * Math.sqrt(recent.reduce((a, x) => a + (x - middle) ** 2, 0) / 20), wide = (middle * pct) / 100;
      return [middle + spread, middle - spread, middle + wide, middle - wide];
    };
    const drawn = bars.slice(19).map((b, k) => ({ time: b[0] as any, edges: edges(k + 19) }));
    s.bands.forEach((line: any, n: number) => line.setData((n < 2 ? bollinger : envelope) ? drawn.map((d) => ({ time: d.time, value: d.edges[n] })) : []));
    s.volume.setData(bars.map((b) => ({ time: b[0] as any, value: b[5] })));
    if (today && bars.length && today.time >= (bars[bars.length - 1][0] as string)) s.candles.update(today);
    s.lines.forEach((line: any) => s.candles.removePriceLine(line));
    const chosen = (shapes ?? []).find((x) => x.name === focus);
    s.lines = [...levels, ...(chosen ? [{ price: chosen.level, color: chosen.side === "up" ? "--violet" : "--yellow" }] : [])]
      .map((l) => s.candles.createPriceLine({ price: l.price, title: "", color: v(l.color), lineStyle: 2, lineWidth: chosen ? 1 : 2, axisLabelVisible: true }));
    s.drawn.forEach((line: any) => s.chart.removeSeries(line));
    s.drawn = (chosen ? [chosen] : (shapes ?? []).slice(0, 3)).map((shape) => {
      const line = s.chart.addSeries(LineSeries, { color: v(shape.side === "up" ? "--violet" : "--yellow"), lineWidth: chosen ? 4 : 2, priceLineVisible: false, lastValueVisible: false, crosshairMarkerVisible: false, pointMarkersVisible: !!chosen });
      line.setData([...new Map(shape.points.map(([t, y]) => [t, y]))].map(([time, value]) => ({ time: time as any, value })));
      return line;
    });
    const signal = (signals ?? []).find((x) => x.name === focus);
    const buys = (bought ?? []).filter((b) => bars.some((x) => x[0] === b.time) || b.time === today?.time)
      .map((b) => ({ time: b.time as any, position: "atPriceBottom" as const, price: b.price, shape: "arrowUp" as const, color: v("--blue"), size: 2, text: "B" }));
    const mark = signal ? [{ time: signal.time as any, position: signal.side === "up" ? "belowBar" as const : "aboveBar" as const, shape: signal.side === "up" ? "arrowUp" as const : "arrowDown" as const, color: v("--violet"), size: 2 }] : [];
    s.markers.setMarkers([...buys, ...mark].sort((a, b) => (a.time < b.time ? -1 : a.time > b.time ? 1 : 0)));
    if (s.ranged !== days) { scale.setVisibleLogicalRange({ from: bars.length - days, to: bars.length + 2 }); s.ranged = days; }
    else if (kept) scale.setVisibleRange(kept);
    // on first picking a pattern, bring it into view if it starts further back
    if (focus && s.focused !== focus) {
      const first = chosen ? chosen.points[0]?.[0] : signal?.time;
      const at = bars.findIndex((b) => b[0] === first);
      const seen = scale.getVisibleLogicalRange();
      if (at >= 0 && seen && at < seen.from) scale.setVisibleLogicalRange({ from: at - 5, to: bars.length + 2 });
    }
    s.focused = focus;
  }, [bars, levels, days, shapes, signals, focus, bought, timed, theme, bollinger, envelope, today?.time, today?.open, today?.high, today?.low, today?.close]);
  return (
    <>
      <div ref={box} className="candles" />
      <div className="chart-key">
        {levels.map((l) => <span key={l.title}><i style={{ background: `var(${l.color})` }} />{title(l.title)} {l.price.toLocaleString("en-IN", { maximumFractionDigits: 2 })}</span>)}
        <span><i style={{ background: "var(--orange)" }} />{timed ? "20-candle" : "20-day"} average</span>
        <label><input type="checkbox" checked={bollinger} onChange={(e) => { setBollinger(e.target.checked); localStorage.setItem("bollinger", e.target.checked ? "on" : "off"); }} /><i style={{ background: "var(--blue)" }} />Bollinger bands</label>
        <label><input type="checkbox" checked={envelope} onChange={(e) => { setEnvelope(e.target.checked); localStorage.setItem("envelope", e.target.checked ? "on" : "off"); }} /><i style={{ background: "var(--muted)" }} />Envelope ({pct}%)</label>
      </div>
      <div className="chart-picks">
        {(shapes ?? []).map((x) => <button type="button" key={x.name} aria-pressed={focus === x.name} onClick={() => setFocus?.(focus === x.name ? undefined : x.name)}>
          <i style={{ background: x.side === "up" ? "var(--violet)" : "var(--yellow)" }} />{title(x.name)}</button>)}
        {focus && <button type="button" onClick={() => setFocus?.(undefined)}>Show all</button>}
      </div>
    </>
  );
}

/** A small line of recent prices, green if it ends higher than it began. */
export function Spark({ values }: { values: number[] }) {
  if (values.length < 2) return null;
  const low = Math.min(...values), span = Math.max(...values) - low || 1;
  const points = values.map((v, i) => `${(100 * i) / (values.length - 1)},${30 - (28 * (v - low)) / span}`).join(" ");
  const color = values[values.length - 1] >= values[0] ? "var(--up)" : "var(--down)";
  return (
    <svg className="spark" viewBox="0 0 100 32" preserveAspectRatio="none" aria-hidden="true">
      <polygon points={`0,32 ${points} 100,32`} fill={color} opacity="0.12" />
      <polyline points={points} fill="none" stroke={color} strokeWidth="2" vectorEffect="non-scaling-stroke" />
    </svg>
  );
}
