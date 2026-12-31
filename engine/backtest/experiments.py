"""Tries the listed rule changes on early years and judges only the best one on later years."""

from datetime import date, datetime

from engine.ingest.store import Store

from . import report, signals, simulate

FILTERS = ("kinds", "moods", "strength_at_least", "median_value_at_least_rs")


def keep(picks: dict, moods: dict, variant: dict) -> dict:
    """The signals a variant would still take. It can only narrow the current rules."""
    out = {}
    for day, chosen in picks.items():
        if "moods" in variant and moods.get(day) not in variant["moods"]:
            continue
        out[day] = [p for p in chosen
                    if ("kinds" not in variant or p["kind"] in variant["kinds"])
                    and p["strength"] >= variant.get("strength_at_least", 0)
                    and p["median_value"] >= variant.get("median_value_at_least_rs", 0)]
    return out


def test(data, days, picks, moods, config, variant: dict) -> dict:
    params = {k: v for k, v in variant.items() if k not in FILTERS}
    return simulate.measure(simulate.run(data, days, keep(picks, moods, variant), moods, config, params,
                                         min_score=config["rules"]["signals"]["min_total_score"]))


def split(days: list, plan: dict) -> tuple[list, list]:
    first, last = date.fromisoformat(plan["choose"]["from"]), date.fromisoformat(plan["choose"]["to"])
    judge = date.fromisoformat(plan["judge"]["from"])
    if judge <= last:
        raise ValueError("the judge years must come after the choose years")
    return [d for d in days if first <= d <= last], [d for d in days if d >= judge]


def pick(data, choose_days, picks, moods, config) -> tuple[str, dict]:
    """Only the choose days are passed in, so later years cannot influence the choice."""
    plan = config["experiments"]
    picks = {d: p for d, p in picks.items() if d <= choose_days[-1]}
    scores = {name: test(data, choose_days, picks, moods, config, v) for name, v in plan["variants"].items()}
    enough = [n for n, m in scores.items() if m["trades"] >= plan["min_trades_to_pick"]]
    if not enough:
        raise ValueError("no variant has enough trades to be judged")
    return max(enough, key=lambda n: scores[n]["per_year_pct"]), scores


def run(store: Store, config: dict, now: datetime, say=print) -> list[str]:
    start = date.fromisoformat(config["backtest"]["start"])
    say("Loading prices")
    data, benchmark, vix, world = report.load(store, config, now)
    say("Working out past signals (several minutes)")
    picks, moods, _ = signals.candidates(data, benchmark, vix, world, config, start)
    choose_days, judge_days = split([d for d in benchmark["date"] if d >= start], config["experiments"])
    say("Trying the changes on the choose years")
    best, scores = pick(data, choose_days, picks, moods, config)

    def years(days):
        return f"{days[0].year} to {days[-1].year}"

    header = f"{'':<34}{'a year':>8}{'total':>10}{'worst':>9}{'trades':>8}{'won':>7}{'avg R':>7}"
    lines = [f"Swing rule experiments, config version {config['version']}.", "",
             f"Step 1, {years(choose_days)} only (used to choose):", header]
    lines += [report.line(name, m) for name, m in sorted(scores.items(), key=lambda kv: -kv[1]["per_year_pct"])]
    lines.append(report.line("Nifty 50 (price only)", report.benchmark_figures(benchmark, choose_days)))
    judged = test(data, judge_days, picks, moods, config, config["experiments"]["variants"][best])
    nifty = report.benchmark_figures(benchmark, judge_days)
    lines += ["", f"Step 2, {years(judge_days)} (not used to choose):", header,
              report.line(f"Chosen: {best}", judged),
              report.line("current_rules", test(data, judge_days, picks, moods, config, {})),
              report.line("Nifty 50 (price only)", nifty)]
    passed = judged["per_year_pct"] > 0 and judged["per_year_pct"] > nifty["per_year_pct"]
    lines += ["", f"Result: {best} {'PASSES' if passed else 'does NOT pass'} (needs to make money and beat Nifty 50).",
              "The later years were already seen in the first backtest, so this is weaker than a truly unseen test.",
              "Delisted companies are missing, and news, flows, sector and company figures are not tested."]
    return lines
