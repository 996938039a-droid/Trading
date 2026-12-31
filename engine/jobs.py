"""Weekly and monthly jobs, backups and the morning's publishing step."""

import shutil
import zipfile
from datetime import datetime
from pathlib import Path

from engine import control
from engine.alerts import telegram
from engine.ingest.store import TABLES, Store
from engine.news import reports
from engine.paper import broker
from engine.publish import cloud, documents
from engine.screeners import report, screen
from engine.simulate import calibration

ROOT = Path(__file__).resolve().parents[1]
KEPT = ("paper_", "intraday_trades", "scan_results", "news_items", "checks", "events", "flows", "macro_releases",
        "sectors", "industries", "shareholding", "fundamentals", "sent_alerts")
BACKUPS_KEPT = 8


def publish(store: Store, config: dict, now: datetime, data_dir: Path, say=print) -> None:
    built = documents.build(store, config, now, data_dir, say=say)
    documents.write(built, data_dir / "publish")
    if cloud.settings():
        cloud.push(built, now.isoformat(), say=say)
    else:
        say("Dashboard data written on this computer (no Supabase settings yet).")


def backup(store: Store, data_dir: Path, now: datetime, say=print) -> Path:
    """Everything that cannot be downloaded again, as CSV files in one zip. Prices are not included."""
    folder = data_dir / "backups"
    work = folder / "work"
    work.mkdir(parents=True, exist_ok=True)
    target = folder / f"backup-{now:%Y%m%d}.zip"
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as out:
        for table in TABLES:
            if table.startswith(KEPT):
                file = work / f"{table}.csv"
                store.db.execute(f"copy {table} to '{file.as_posix().replace(chr(39), chr(39) * 2)}' (header)")
                out.write(file, file.name)
        for name in ("journal.json", "state.json"):
            if (data_dir / name).is_file():
                out.write(data_dir / name, name)
        for file in (ROOT / "config").glob("*.yaml"):
            out.write(file, f"config/{file.name}")
    shutil.rmtree(work)
    for old in sorted(folder.glob("backup-*.zip"))[:-BACKUPS_KEPT]:
        old.unlink()
    say(f"Backup written: {target.name}")
    return target


def weekly(store: Store, config: dict, now: datetime, data_dir: Path, say=print) -> None:
    backup(store, data_dir, now, say=say)
    lines = calibration.run(store, config, now, say=say)
    (data_dir / f"calibration-{now:%Y%m%d-%H%M}.txt").write_text("\n".join(lines), encoding="utf-8")
    summary = broker.summary(store, config, None, "today")[1:]
    problems = broker.reconcile(store, config)
    if now.day <= 7:  # the first Saturday: the monthly long-term scan and review
        market, results = screen.scan(store, config, "long_term", now)
        text = "\n".join(report.scan(market, results, "long_term"))
        (data_dir / f"long-term-{now:%Y%m}.txt").write_text(text, encoding="utf-8")
        say(text)
    publish(store, config, now, data_dir, say=say)
    wanted = reports.needed(store, now.date())
    say("\n".join(reports.lines(wanted)))
    if wanted:
        summary = [*summary, "Annual reports to download: " + ", ".join(r["file"] for r in wanted)]
    verdict = next((line for line in lines if line.startswith("Verdict:")), "")
    telegram.send("\n".join(["Weekly report (fake money)", *summary, *problems, verdict,
                             "New signals are paused." if control.paused() else ""]), say=say)
