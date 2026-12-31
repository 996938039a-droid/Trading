# trading

Personal research and fake money trading system for NSE stocks. It suggests and explains. It never places real orders.

**Where things stand:** Phase 1 is done. Its check passed on 30 December: 154 tests pass and `tr doctor` reports a working Kite session on the owner's computer. Phase 2 has not started.

| File | What it holds |
| --- | --- |
| `docs/PRD.md`, `ARCHITECTURE.md`, `ANALYST_RULES.md`, `BUILD_GUIDE.md` | The plan |
| `docs/RESEARCH.md` | What each data source gives, costs and allows |
| `docs/AUTOMATION.md`, `config/search_terms.yaml` | What runs by itself, and what Claude searches for |
| `docs/DECISIONS.md` | Open questions, each with a recommendation |
| `docs/DATA_DICTIONARY.md`, `UI_SPEC.md`, `WORKED_EXAMPLES.md` | Tables, screens and expected answers |
| `CLAUDE.md`, `.claude/` | Safety rules for Claude Code |
| `web/artifact-demo/` | Sample screen with made-up data |

Tests: `uv run pytest`

## Daily use

Automatic: run `scripts/setup-morning-task.ps1` once (PowerShell, in this folder). On weekdays at 06:05 it waits for your
`kite auth login` until 08:30, then fetches, checks and runs the fake accounts. The web search (`/collect`) is scheduled
separately as a Claude desktop task. The computer must be on; the desktop app must be open for the search.

Dashboard, phone alerts and schedules: see docs/SETUP.md.

```
uv run tr web                        # dashboard on this computer
uv run tr reports                    # annual report PDFs to save in data/reports
uv run tr pause                      # kill switch (tr resume to undo)
uv run tr replay 2026-12-01 2026-12-30   # intraday desk on recorded days
```

By hand:

```
uv run tr fetch          # new prices and world series (needs `kite auth login`)
uv run tr health         # is the stored data usable?
uv run tr scan swing     # or: tr scan long
uv run tr explain INFY   # why one stock passed or failed
uv run tr fetch sectors  # each company's sector (Yahoo)
# in Claude Code, in this folder: /collect   (web search for news, flows, releases and company facts)
```

Fake money, each trading morning before 9:15: `kite auth login`, then `uv run tr daily`
(or `uv run tr paper` to use stored prices only). No order ever leaves the computer.
