"""
Wayback Machine CDX API backfill scanner for historical MCC PG Counselling PDFs (2022–2025).
Saves discovered snapshot URLs to data/history/backfill_manifest.json (and downloads PDFs
with --download) so Mednerd builds multi-year closing-rank trends at zero cost.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List

import requests

ROOT = Path(__file__).resolve().parents[1]
HISTORY_DIR = ROOT / "data" / "history"
MANIFEST_PATH = HISTORY_DIR / "backfill_manifest.json"
CDX_URL = "https://web.archive.org/cdx/search/cdx"

QUERIES = [
    "mcc.nic.in/pg-medical-counselling/*",
    "mcc.nic.in/archive-pg/*",
    "cdnbbsr.s3waas.gov.in/*mec*pg*allotment*",
]


def query_cdx(url_pattern: str, year: int, limit: int = 40) -> List[Dict]:
    params = {
        "url": url_pattern,
        "from": f"{year}0101",
        "to": f"{year}1231",
        "output": "json",
        "filter": ["statuscode:200", "mimetype:application/pdf"],
        "collapse": "urlkey",
        "limit": limit,
    }
    resp = requests.get(CDX_URL, params=params, timeout=25)
    resp.raise_for_status()
    rows = resp.json()
    if not rows or len(rows) < 2:
        return []
    headers = rows[0]
    out = []
    for r in rows[1:]:
        item = dict(zip(headers, r))
        ts = item.get("timestamp", "")
        orig = item.get("original", "")
        if not orig.lower().endswith(".pdf"):
            continue
        out.append({
            "year": year,
            "timestamp": ts,
            "original_url": orig,
            "archive_url": f"https://web.archive.org/web/{ts}id_/{orig}",
        })
    return out


def download_snapshot(item: Dict, out_dir: Path) -> bool:
    out_dir.mkdir(parents=True, exist_ok=True)
    digest = hashlib.sha256(item["original_url"].encode("utf-8")).hexdigest()[:12]
    dest = out_dir / f"{item['year']}_{digest}.pdf"
    if dest.exists() and dest.stat().st_size > 1000:
        return False
    r = requests.get(item["archive_url"], timeout=45)
    if r.ok and r.content.startswith(b"%PDF"):
        dest.write_bytes(r.content)
        item["local_file"] = str(dest.relative_to(ROOT))
        item["bytes"] = len(r.content)
        return True
    return False


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--years", nargs="+", type=int, default=[2022, 2023, 2024, 2025])
    parser.add_argument("--download", action="store_true", help="Actually download discovered PDFs")
    parser.add_argument("--max-per-year", type=int, default=15)
    args = parser.parse_args()

    HISTORY_DIR.mkdir(parents=True, exist_ok=True)
    snapshots: List[Dict] = []
    seen = set()

    for year in args.years:
        year_found = 0
        for pat in QUERIES:
            if year_found >= args.max_per_year:
                break
            try:
                items = query_cdx(pat, year, limit=args.max_per_year)
            except Exception as exc:
                print(f"[WARN] CDX {year} {pat}: {exc}")
                continue
            for it in items:
                if it["original_url"] in seen:
                    continue
                seen.add(it["original_url"])
                if args.download:
                    try:
                        download_snapshot(it, HISTORY_DIR / str(year) / "raw")
                    except Exception as exc:
                        it["download_error"] = str(exc)
                snapshots.append(it)
                year_found += 1
                if year_found >= args.max_per_year:
                    break

    MANIFEST_PATH.write_text(
        json.dumps(
            {
                "updated_utc": datetime.now(timezone.utc).isoformat(),
                "years": args.years,
                "total_snapshots": len(snapshots),
                "items": snapshots,
            },
            indent=2,
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    print(f"Wayback backfill complete: {len(snapshots)} snapshots indexed -> {MANIFEST_PATH}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
