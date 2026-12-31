"""Annual reports the owner downloads as PDFs. Says which are needed and when a newer one is out.

Indian financial years end on 31 March, and companies must hold their annual meeting (with the
report) within six months, so a year's report is expected by 30 September.
"""

import re
from datetime import date
from pathlib import Path

from engine.ingest.store import Store

FOLDER = Path(__file__).resolve().parents[2] / "data" / "reports"
MOST = 15
NAME = re.compile(r"[A-Z0-9&-]{1,20}-FY\d{4}\.pdf")


def latest_year(today: date) -> int:
    """The newest financial year (named by the year it ends in) whose report should be out."""
    return today.year if today >= date(today.year, 9, 30) else today.year - 1


def filename(symbol: str, year: int) -> str:
    return f"{symbol}-FY{year}.pdf"


def wanted(store: Store) -> list[str]:
    """Companies the desks care about: holdings, waiting orders, then the latest ideas."""
    rows = store.query("""
        select symbol from (
            select symbol, 0 as place, 0.0 as score from paper_positions
            union all select symbol, 1, score from paper_orders where status = 'waiting'
            union all select symbol, 2, total from scan_results
              where desk = 'swing' and status = 'signal' and date = (select max(date) from scan_results where desk = 'swing')
        ) group by symbol order by min(place), max(score) desc""")
    return [r[0] for r in rows][:MOST]


def needed(store: Store, today: date, folder: Path | None = None) -> list[dict]:
    """One line for each company whose newest expected report has not been read yet."""
    folder = folder or FOLDER
    year = latest_year(today)
    names = dict(store.query("select symbol, name from companies"))
    read = {r[0]: r[1] for r in store.query("select symbol, max(period_end) from fundamentals where "
                                            "source like 'annual report%' group by symbol")}
    out = []
    for symbol in wanted(store):
        have = read.get(symbol)
        if have and have >= date(year, 3, 31):
            continue
        file = filename(symbol, year)
        out.append({"symbol": symbol, "name": names.get(symbol, symbol), "year": year, "file": file,
                    "status": "downloaded, waiting to be read" if (folder / file).is_file() else
                              "a newer report is out" if have else "not downloaded"})
    return out


def extract(folder: Path | None = None, say=print) -> list[str]:
    """Turn each saved PDF into a text file with page numbers, so it can be searched and read."""
    from pypdf import PdfReader

    folder = folder or FOLDER
    done = []
    for pdf in sorted(folder.glob("*.pdf")) if folder.is_dir() else []:
        if not NAME.fullmatch(pdf.name):
            continue
        target = folder / "text" / f"{pdf.stem}.txt"
        if not target.is_file() or target.stat().st_mtime < pdf.stat().st_mtime:
            try:
                pages = [page.extract_text() or "" for page in PdfReader(pdf).pages]
            except Exception as error:  # a damaged file must not stop the others
                say(f"  could not read {pdf.name}: {type(error).__name__}")
                continue
            if not any(p.strip() for p in pages):
                say(f"  {pdf.name} has no text in it (it is probably scanned pictures)")
            target.parent.mkdir(exist_ok=True)
            target.write_text("".join(f"\n=== page {n} ===\n{text}" for n, text in enumerate(pages, 1)), encoding="utf-8")
        done.append(target.name)
    return done


def lines(found: list[dict]) -> list[str]:
    if not found:
        return ["Annual reports: nothing is needed."]
    out = [f"Annual reports to save in {FOLDER} (from each company's investor page or bseindia.com):"]
    return out + [f"  {r['file']:<28} {r['name']}: {r['status']}" for r in found]
