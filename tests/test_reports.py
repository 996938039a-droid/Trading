"""Annual report PDFs, on made-up companies."""

import json
from datetime import date

from engine import config
from engine.ingest.store import Store, utc
from engine.news import findings, reports

from test_screens import NOW

CONFIG = config.load()


def ideas(store):
    store.put("scan_results", [{"date": NOW.date(), "desk": "swing", "symbol": "INFY", "status": "signal", "total": 70.0}])


def test_year_due_and_reminder(tmp_path, monkeypatch):
    monkeypatch.setattr(reports, "FOLDER", tmp_path)
    assert reports.latest_year(date(2026, 9, 29)) == 2025 and reports.latest_year(date(2026, 9, 30)) == 2026
    store = Store()
    ideas(store)
    [need] = reports.needed(store, NOW.date())
    assert need["file"] == "INFY-FY2026.pdf" and need["status"] == "not downloaded"
    (tmp_path / "INFY-FY2026.pdf").write_bytes(b"%PDF")
    assert reports.needed(store, NOW.date())[0]["status"].startswith("downloaded")
    line = {"kind": "fundamentals", "symbol": "INFY", "period_end": "2026-03-31", "file": "INFY-FY2026.pdf",
            "pages": [10], "roce_pct": 30.0}
    stored, refused = findings.load(store, CONFIG, [json.dumps(line)], {"INFY"}, NOW)
    assert stored == {"fundamentals": 1} and not refused
    assert reports.needed(store, NOW.date()) == []
    assert reports.needed(store, date(2027, 10, 1))[0]["status"] == "a newer report is out"


def test_only_the_companys_own_saved_file_counts(tmp_path, monkeypatch):
    monkeypatch.setattr(reports, "FOLDER", tmp_path)
    (tmp_path / "TCS-FY2026.pdf").write_bytes(b"%PDF")
    base = {"kind": "fundamentals", "symbol": "INFY", "period_end": "2026-03-31", "pages": [1], "roce_pct": 1.0}
    for name in ("INFY-FY2026.pdf", "TCS-FY2026.pdf", "../INFY-FY2026.pdf"):
        stored, refused = findings.load(Store(), CONFIG, [json.dumps(base | {"file": name})], {"INFY"}, NOW)
        assert stored == {} and refused
