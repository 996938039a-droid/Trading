# trading

Personal research and fake money trading system for NSE stocks. It suggests and explains. It never places real orders.

**Where things stand:** guardrails (Step 0) and research (Step 0.5) are written. Phase 1 waits for the owner's answers in `docs/DECISIONS.md`.

| File | What it holds |
| --- | --- |
| `docs/PRD.md`, `ARCHITECTURE.md`, `ANALYST_RULES.md`, `BUILD_GUIDE.md` | The plan |
| `docs/RESEARCH.md` | What each data source gives, costs and allows |
| `docs/AUTOMATION.md`, `config/search_terms.yaml` | What runs by itself, and what Claude searches for |
| `docs/DECISIONS.md` | Open questions, each with a recommendation |
| `docs/DATA_DICTIONARY.md`, `UI_SPEC.md`, `WORKED_EXAMPLES.md` | Tables, screens and expected answers |
| `CLAUDE.md`, `.claude/` | Safety rules for Claude Code |
| `web/artifact-demo/` | Sample screen with made-up data |

Tests: `uvx pytest tests`
