# trading

Personal research and fake money trading system for NSE stocks. It suggests and explains. It never places real orders.

**Where things stand:** Phase 1 is built (folders, `tr` command, rules files, read-only Kite wrapper). Its check is **pending, not passed**: there is no Kite account yet, so `tr doctor` cannot report a session (see D12 in `docs/DECISIONS.md`).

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
