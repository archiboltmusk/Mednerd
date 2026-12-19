"""
Extracts allotment & seat-matrix rows from downloaded MCC/NMC/State PDFs,
normalizes college/quota/course names, computes round-wise closing ranks,
and writes clean JSON + CSV feeds for Mednerd.
"""
from __future__ import annotations

import csv
import json
import re
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional, Tuple

try:
    import pdfplumber
except ImportError:
    pdfplumber = None

try:
    from pypdf import PdfReader
except ImportError:
    PdfReader = None

ROOT = Path(__file__).resolve().parents[1]
RAW_DIR = ROOT / "data" / "raw"
LATEST_DIR = ROOT / "data" / "latest"

QUOTA_ALIASES = {
    "all india": "AIQ",
    "aiq": "AIQ",
    "deemed": "Deemed",
    "mng": "Deemed",
    "dnb": "DNB",
    "du": "DU",
    "delhi university": "DU",
    "bhu": "BHU",
    "amu": "AMU",
    "ip": "IPU",
    "esic": "ESIC",
    "afms": "AFMS",
}


def canonical_college(name: str) -> str:
    s = re.sub(r"\s+", " ", (name or "")).strip(" ,.-")
    s = re.sub(r"\bGovt\.?(?=\s|$|,)", "Government", s, flags=re.I)
    s = re.sub(r"\bMed\.?\s*Coll\.?(?=\s|$|,)", "Medical College", s, flags=re.I)
    s = re.sub(r"\bInst\.?(?=\s|$|,)", "Institute", s, flags=re.I)
    s = re.sub(r"\bHosp\.?(?=\s|$|,)", "Hospital", s, flags=re.I)
    return s


def canonical_quota(raw: str) -> str:
    low = (raw or "").strip().lower()
    for k, v in QUOTA_ALIASES.items():
        if k in low:
            return v
    return raw.strip() if raw else "Unknown"


def extract_round(filename: str) -> str:
    low = filename.lower()
    for r in ("stray", "mop", "round_3", "round3", "r3", "round_2", "round2", "r2", "round_1", "round1", "r1"):
        if r in low:
            if "stray" in r:
                return "Stray"
            if "mop" in r:
                return "Mop-Up"
            if "3" in r:
                return "R3"
            if "2" in r:
                return "R2"
            if "1" in r:
                return "R1"
    return "Unknown"


def parse_rank(val: str) -> Optional[int]:
    digits = re.sub(r"[^\d]", "", val or "")
    if not digits:
        return None
    n = int(digits)
    return n if 1 <= n <= 500000 else None


def extract_rows_from_pdf(pdf_path: Path) -> List[Dict]:
    rows: List[Dict] = []
    round_label = extract_round(pdf_path.name)

    if pdfplumber is not None:
        with pdfplumber.open(pdf_path) as pdf:
            for page in pdf.pages:
                for table in (page.extract_tables() or []):
                    for raw_row in table:
                        if not raw_row or len(raw_row) < 4:
                            continue
                        cleaned = [re.sub(r"\s+", " ", (c or "")).strip() for c in raw_row]
                        joined = " ".join(cleaned).lower()
                        if "rank" in joined and ("institute" in joined or "college" in joined):
                            continue
                        # Heuristic matching for MCC allotment style rows: [SNo/Rank, Quota, Institute, Course, Category...]
                        rank = parse_rank(cleaned[1]) or parse_rank(cleaned[0])
                        if rank is None:
                            continue
                        quota = canonical_quota(cleaned[2] if len(cleaned) > 2 else "")
                        institute = canonical_college(cleaned[3] if len(cleaned) > 3 else "")
                        course = cleaned[4] if len(cleaned) > 4 else "Unknown"
                        category = cleaned[5] if len(cleaned) > 5 else "All"
                        if len(institute) < 5:
                            continue
                        rows.append({
                            "round": round_label,
                            "rank": rank,
                            "quota": quota,
                            "institute": institute,
                            "course": course,
                            "category": category,
                            "source_file": pdf_path.name,
                        })
        return rows

    if PdfReader is not None:
        reader = PdfReader(str(pdf_path))
        for page in reader.pages:
            text = page.extract_text() or ""
            for line in text.splitlines():
                m = re.match(r"^\s*(\d{1,6})\s+(AIQ|DNB|Deemed|DU|BHU|AMU|ESIC)\s+(.+?)\s+(MD|MS|DNB)\s+(.+?)\s*$", line, re.I)
                if m:
                    rows.append({
                        "round": round_label,
                        "rank": int(m.group(1)),
                        "quota": canonical_quota(m.group(2)),
                        "institute": canonical_college(m.group(3)),
                        "course": f"{m.group(4).upper()} {m.group(5).strip()}",
                        "category": "All",
                        "source_file": pdf_path.name,
                    })
    return rows


def compute_net_roi_3yr(monthly_stipend: int, annual_tuition: int, bond_penalty: int = 0) -> int:
    return (36 * monthly_stipend) - (3 * annual_tuition) - bond_penalty


def build_closing_ranks(all_rows: List[Dict]) -> List[Dict]:
    grouped: Dict[Tuple[str, str, str, str, str], Dict] = {}
    for r in all_rows:
        key = (r["institute"], r["course"], r["quota"], r["category"], r["round"])
        existing = grouped.get(key)
        if existing is None:
            grouped[key] = {
                "institute": r["institute"],
                "course": r["course"],
                "quota": r["quota"],
                "category": r["category"],
                "round": r["round"],
                "opening_rank": r["rank"],
                "closing_rank": r["rank"],
                "allotments": 1,
            }
        else:
            existing["opening_rank"] = min(existing["opening_rank"], r["rank"])
            existing["closing_rank"] = max(existing["closing_rank"], r["rank"])
            existing["allotments"] += 1
    return sorted(grouped.values(), key=lambda x: (x["course"], x["closing_rank"]))


def main() -> int:
    LATEST_DIR.mkdir(parents=True, exist_ok=True)
    pdfs = sorted(RAW_DIR.glob("*.pdf"))
    all_rows: List[Dict] = []

    for pdf_path in pdfs:
        try:
            all_rows.extend(extract_rows_from_pdf(pdf_path))
        except Exception as exc:
            print(f"[WARN] Failed parsing {pdf_path.name}: {exc}")

    closing_ranks = build_closing_ranks(all_rows)

    (LATEST_DIR / "closing_ranks.json").write_text(
        json.dumps(
            {
                "updated_utc": datetime.now(timezone.utc).isoformat(),
                "source_pdf_count": len(pdfs),
                "total_rows_parsed": len(all_rows),
                "records": closing_ranks,
            },
            indent=2,
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    csv_path = LATEST_DIR / "allotments_summary.csv"
    with csv_path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(
            f,
            fieldnames=["institute", "course", "quota", "category", "round", "opening_rank", "closing_rank", "allotments"],
        )
        writer.writeheader()
        writer.writerows(closing_ranks)

    print(f"Parsed {len(pdfs)} PDFs -> {len(all_rows)} rows -> {len(closing_ranks)} closing-rank records.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
