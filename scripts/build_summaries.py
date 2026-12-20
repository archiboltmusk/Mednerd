"""Generate lightweight summary JSONs for instant browser loading on GitHub Pages."""
from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LIVE_DIR = ROOT / "data" / "live" / "2026"
MASTER_PATH = ROOT / "data" / "master" / "colleges_master.json"
QUARANTINE_PATH = ROOT / "data" / "quarantine" / "quarantine_report.json"


def norm_key(s: str) -> str:
    s = str(s or "").lower()
    s = re.sub(r"\(nbems(?:-diploma)?\)", "dnb", s)
    return re.sub(r"[^a-z0-9]+", " ", s).strip()


def main() -> int:
    cr_path = LIVE_DIR / "closing_ranks.json"
    vac_path = LIVE_DIR / "vacancies.json"

    cr_data = json.loads(cr_path.read_text(encoding="utf-8")) if cr_path.exists() else {}
    cr_recs = cr_data.get("records", [])

    vac_data = json.loads(vac_path.read_text(encoding="utf-8")) if vac_path.exists() else {}
    vac_recs = vac_data.get("records", [])

    master_count = 0
    if MASTER_PATH.exists():
        m = json.loads(MASTER_PATH.read_text(encoding="utf-8"))
        master_count = len(m) if isinstance(m, list) else 0

    quarantined_count = 0
    if QUARANTINE_PATH.exists():
        q = json.loads(QUARANTINE_PATH.read_text(encoding="utf-8"))
        quarantined_count = int(q.get("count", len(q.get("items", []))))

    vac_2026 = [v for v in vac_recs if str(v.get("year", "2026")) == "2026"]
    vac_2025 = [v for v in vac_recs if str(v.get("year", "")) == "2025"]
    clear_2026 = [v for v in vac_2026 if v.get("vacancy_type") == "Clear Vacancy"]

    by_branch: dict[str, int] = {}
    by_inst_branch: dict[str, int] = {}
    total_clear_seats = 0

    for v in clear_2026:
        seats = int(v.get("total_seats") or 0)
        if seats <= 0:
            continue
        total_clear_seats += seats
        bk = norm_key(v.get("branch", ""))
        ik = norm_key(str(v.get("institute", ""))[:32])
        if bk:
            by_branch[bk] = by_branch.get(bk, 0) + seats
            if ik:
                k = f"{ik}||{bk}"
                by_inst_branch[k] = by_inst_branch.get(k, 0) + seats

    summary = {
        "updated_utc": datetime.now(timezone.utc).isoformat(),
        "year": "2026",
        "vacancy_type": "Clear Vacancy",
        "rows_2026": len(vac_2026),
        "rows_2025": len(vac_2025),
        "clear_2026_rows": len(clear_2026),
        "clear_2026_seats": total_clear_seats,
        "by_branch": by_branch,
        "by_inst_branch": by_inst_branch,
    }
    sum_path = LIVE_DIR / "vacancies_summary.json"
    sum_path.write_text(json.dumps(summary, separators=(",", ":"), ensure_ascii=False), encoding="utf-8")

    meta = {
        "updated_utc": cr_data.get("updated_utc") or datetime.now(timezone.utc).isoformat(),
        "closing_ranks_count": len(cr_recs),
        "state_tagged_count": sum(1 for r in cr_recs if r.get("state")),
        "vacancies_total_rows": len(vac_recs),
        "vacancies_2026_rows": len(vac_2026),
        "vacancies_2025_rows": len(vac_2025),
        "clear_2026_seats": total_clear_seats,
        "master_colleges_count": master_count,
        "quarantined_files": quarantined_count,
    }
    meta_path = LIVE_DIR / "meta.json"
    meta_path.write_text(json.dumps(meta, indent=2, ensure_ascii=False), encoding="utf-8")

    print(
        f"BUILT: meta.json ({meta_path.stat().st_size:,} B) | "
        f"vacancies_summary.json ({sum_path.stat().st_size:,} B) | "
        f"CR={len(cr_recs)} | VAC26={len(vac_2026)} | CLEAR26_SEATS={total_clear_seats}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
