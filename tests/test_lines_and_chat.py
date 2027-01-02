import json
import threading
import time

from engine import chat, chat_online, cli, config
from engine.backtest import stall
from engine.strategies import lines

CONFIG = config.load()


def test_band_signals_name_a_stretched_price():
    found = lines.band_signals([100.0] * 30 + [110.0], CONFIG)
    assert {s["name"] for s in found["signals"]} == {"above the top envelope line", "above the top Bollinger band"}
    assert found["bollinger"][0] < found["bollinger"][1] < found["bollinger"][2]
    assert lines.band_signals([100.0] * 5, CONFIG) is None


def test_run_needs_a_rise_above_the_average():
    flat = [100.0] * 40
    assert lines.run_size(flat, flat, flat, 39, 1.0, CONFIG["strategies"]["stall"]) is None
    rising = [100.0 + i for i in range(40)]
    assert lines.run_size(rising, rising, rising, 39, 1.0, CONFIG["strategies"]["stall"]) == 19


def test_levels_are_over_the_price_and_within_reach():
    close = [100 + (i % 20) for i in range(320)]
    high, low = [c + 1 for c in close], [c - 1 for c in close]
    found = lines.above(high, low, close, 300, 2.0, CONFIG)
    assert found and all(close[300] < price <= close[300] + 12 for _, price in found)


def test_outcome_of_reaching_a_level():
    rules = CONFIG["strategies"]["stall"]
    through = [100.0, 106.0] + [106.0] * 40
    assert stall.outcome(through, through, through, 0, 104.0, 1.0, rules) == "through"
    close = [100.0, 103.0, 101.0] + [101.0] * 40
    high = [100.0, 104.5, 101.0] + [101.0] * 40
    assert stall.outcome(high, close, close, 0, 104.0, 1.0, rules) == "turned"
    assert stall.outcome(close, close, close, 0, 120.0, 1.0, rules) == "missed"
    assert stall.outcome(close, close, close, 30, 104.0, 1.0, rules) is None


def put(folder, name, value):
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f"{name}.json").write_text(json.dumps(value), encoding="utf-8")


def sample(tmp_path):
    docs = tmp_path / "publish"
    put(docs, "symbols", {"rows": [["ABCD", "Alpha Beta Limited", 101.5]], "flags": {}})
    put(docs, "stock_ABCD", {"symbol": "ABCD", "name": "Alpha Beta Limited", "score": 62.0,
                             "bars": [[f"2026-01-{d:02d}", 100, 102, 99, 101.5, 1000] for d in range(1, 29)],
                             "verdict": {"score": 3, "new": "wait"}, "news": [{"title": "Order won", "date": "2026-01-20"}]})
    put(docs, "today", {"headline": "Markets are rising", "mood": "up"})


def test_chat_sends_the_stock_data_and_says_what_is_missing(tmp_path):
    sample(tmp_path)
    found = chat.assemble(tmp_path, "How is Alpha Beta doing?", None, chat.settings())
    assert found["symbol"] == "ABCD"
    assert "101.5" in found["data"] and "Order won" in found["data"] and "Markets are rising" in found["data"]
    assert any(m.startswith("Newest price") for m in found["missing"]) and "Combined signal" in found["included"]


def test_chat_says_what_did_not_fit(tmp_path):
    sample(tmp_path)
    small = chat.settings() | {"context_tokens": 700, "answer_tokens": 100}
    found = chat.assemble(tmp_path, "ABCD?", None, small)
    assert found["cut"] or found["left_out"]
    assert chat.tokens(found["data"]) < 600


def test_figures_take_more_reading_room_than_words():
    assert chat.tokens("2026-12-31,2518.90") == 18
    assert chat.tokens("the price rose") == 3
    cut = chat.shorten("## Title\n" + "\n".join(f"- row {n}" for n in range(100)), 60)
    assert cut.startswith("## Title\n- row 0\n") and cut.endswith("\n(cut short)\n") and chat.tokens(cut) <= 65


def test_figures_that_were_not_sent_are_listed():
    assert chat.unmatched("It closed at 101.50, about 102, over 3 days, target 150.", "close: 101.5") == ["150"]


def test_chat_answer_streams_and_checks(tmp_path):
    sample(tmp_path)

    def model(settings, messages):
        assert "DATA" in messages[0]["content"]
        yield "thinking", "999 maybe"
        yield "text", "Close 101.5, target 250."

    out = list(chat.answer(tmp_path, {"question": "ABCD?"}, model=model))
    assert out[0]["meta"]["symbol"] == "ABCD"
    assert out[-1] == {"done": {"unmatched": ["250"]}}


def test_a_broken_out_pattern_gives_a_target_level(monkeypatch):
    monkeypatch.setattr(lines.shapes, "read", lambda *a: [{"status": "broke out", "target": 106.0},
                                                          {"status": "forming", "target": 103.0}])
    flat = [100.0] * 300
    assert ("pattern target", 106.0) in lines.above(flat, flat, flat, 299, 2.0, CONFIG)


def test_opened_pages_are_built_soon_after_they_are_asked_for():
    ticks, lists, built = iter(range(0, 1000, 20)), [set(), {"a"}, {"a"}, {"a", "b"}], []
    cli.watch_opened(print, asked=lambda: lists.pop(0) if lists else set(), build=lambda now, say: built.append(1) or True,
                     seconds=100, sleep=lambda s: None, clock=lambda: next(ticks), talk=lambda say: None)
    assert len(built) == 3                                   # the news at the start, then a and b


def test_a_question_from_the_online_app_is_answered_and_saved(tmp_path):
    sample(tmp_path)
    rows, saved = [{"id": "q1"}], []

    def request(method, path, body=None, prefer=""):
        if method == "GET":
            found, rows[:] = list(rows), []
            return found
        if "status=eq.waiting" in path:
            return [{"id": "q1", "symbol": "ABCD", "question": "How is it?", "history": []}]
        if "id=eq.q1" in path:
            saved.append(body)

    def model(settings, messages):
        yield "thinking", "hm"
        yield "text", "It closed at 101.5."

    assert chat_online.waiting(tmp_path, say=lambda t: None, request=request, model=model, build=lambda d, s: None) == 1
    assert saved[-1]["status"] == "done" and saved[-1]["answer"] == "It closed at 101.5." and saved[-1]["unmatched"] == []


def test_chat_keeps_your_trade_apart_from_the_automatic_accounts(tmp_path):
    sample(tmp_path)
    held = {"symbol": "ABCD", "qty": 10, "entry": 100.0, "stop": 95.0, "target": 112.5}
    put(tmp_path / "publish", "portfolio", {"desks": [{"desk": "current", "holdings": [held | {"entry": 90.0}]},
                                                      {"desk": "mine", "holdings": [held]}]})
    data = chat.assemble(tmp_path, "ABCD?", None, chat.settings())["data"]
    yours, others = (data.split(title)[1].split("\n## ")[0] for title in ("## Your own trade", "## The automatic practice accounts"))
    assert "result_if_target_hit_before_charges: 125" in yours and "result_if_stop_hit_before_charges: -50" in yours
    assert "automatic_account: current" in others and "automatic_account" not in yours
    general = chat.assemble(tmp_path, "How am I doing?", None, chat.settings())["data"]
    assert general.index("account: your own") < general.index("account: automatic, not yours: current")


def test_answer_marks_are_dropped_even_in_pieces():
    pieces = [("thinking", "<answer>?"), ("text", "<"), ("text", "answer"), ("text", ">\nUp 5 "), ("text", "< 6. </ans"), ("text", "wer>")]
    assert "".join(p for k, p in chat.untagged(pieces) if k == "text") == "Up 5 < 6. "


def test_chat_sends_strategy_holdings_report_figures_and_named_bands(tmp_path):
    sample(tmp_path)
    docs = tmp_path / "publish"
    put(docs, "strategies", {"rows": [{"key": "vcp", "name": "Tight swings", "holdings": [{"symbol": "ABCD", "qty": 2, "entry": 90, "stop": 80, "target": 120}]}]})
    put(docs, "report_reads", {"reads": [{"symbol": "ABCD", "year": 2026, "status": "read", "ratios": [{"label": "Debt to equity", "value": 0.4}]}]})
    put(docs, "buys", {"buys": {"ABCD": [{"day": "2026-01-02", "price": 100, "daily": {"shapes": [{"name": "double bottom"}], "candles": [], "bars": [[1]]}}]}})
    page = json.loads((docs / "stock_ABCD.json").read_text())
    put(docs, "stock_ABCD", page | {"band_signals": {"bollinger": [95, 100, 105], "envelope": [97, 100, 103], "signals": []}})
    text = chat.assemble(tmp_path, "ABCD?", None, chat.settings())["data"]
    for expected in ("Tight swings", "Debt to equity", "double bottom", "bottom: 95; middle: 100; top: 105"):
        assert expected in text, expected


def test_chat_spells_out_short_names_and_sends_todays_candles(tmp_path):
    sample(tmp_path)
    docs = tmp_path / "publish"
    put(docs, "today", {"mood": "up", "sectors": [{"name": "Auto", "strength": 5.74, "momentum": 3.28}]})
    put(docs, "today_ABCD", {"date": "2026-01-29", "m15": {"bars": [[1769591700, 1, 2, 1, 2, 900], [1769678100, 7, 8, 7, 8, 32174]]},
                             "daily": {"candles": [{"name": "doji"}]}})
    data = chat.assemble(tmp_path, "ABCD?", None, chat.settings())["data"]
    assert "typical_3_month_change_pct: 5.74" in data and "if_you_do_not_hold_it: wait" in data and "doji" in data
    assert "2026-01-29 09:15,7,8,7,8,32" in data and "2026-01-28 09:15" not in data


def test_chat_measures_pause_levels_from_the_newest_price():
    past = {"periods": [{}, {"reached_pct": 90.8, "turned_pct": 51.1, "chance_pct": 56.0}], "means_something": False}
    text = chat.pauses({"close": 100.0, "on_run": False, "levels": [{"kind": "envelope", "price": 101.0, "past": past},
                                                                  {"kind": "round number", "price": 110.0, "past": past}]}, 104.0)
    assert "envelope 101: already passed" in text and "round number 110: 5.77% above the newest price" in text
    assert "reached 91% of the time" in text and "no better than chance" in text


def test_the_thinking_step_is_off_unless_asked_for(tmp_path):
    sample(tmp_path)
    asked = []

    def model(settings, messages):
        asked.append(messages[-1]["content"])
        yield "text", "ok"

    for on in (False, True):
        list(chat.answer(tmp_path, {"question": "ABCD?"}, chat.settings() | {"thinking": on}, model))
    assert asked == ["ABCD? /no_think", "ABCD?"]


def test_news_is_read_every_ten_minutes_with_no_page_asked_for():
    ticks, built = iter(range(0, 2000, 100)), []
    cli.watch_opened(print, asked=lambda: set(), build=lambda now, say: built.append(1) or True,
                     seconds=1500, sleep=lambda s: None, clock=lambda: next(ticks), talk=lambda say: None)
    assert len(built) == 3                                   # at once, then at 600 and 1200 seconds


def test_news_goes_on_while_a_long_answer_finishes():
    done, ticks, built = threading.Event(), iter(range(0, 4000, 100)), []

    def build(now, say):
        built.append(1)
        if len(built) == 5:                                  # past the end of the run, which is at 1500 seconds
            done.set()
        return True

    cli.watch_opened(print, asked=lambda: set(), build=build, seconds=1500, sleep=lambda s: time.sleep(0.01),
                     clock=lambda: next(ticks), talk=lambda say: done.wait(10))
    assert len(built) == 5
