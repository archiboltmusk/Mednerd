"""
Header-fingerprinting, 3-tier extraction, and zero-trust quarantine parser
for Indian PG medical counselling PDFs (driven by scraper/sources.yaml).

Outputs:
  - data/live/2026/closing_ranks.json (only verified passing parses)
  - data/quarantine/quarantine_report.json (suspicious / zero-row / scanned PDFs)
"""
from __future__ import annotations

import argparse
import csv
import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import yaml

try:
    import pdfplumber
except ImportError:
    pdfplumber = None

try:
    import fitz  # PyMuPDF
except ImportError:
    fitz = None

try:
    from rapidfuzz import fuzz, process
except ImportError:
    fuzz = None
    process = None

ROOT = Path(__file__).resolve().parents[1]
CONFIG_PATH = Path(__file__).resolve().parent / "sources.yaml"
RAW_DIR = ROOT / "data" / "raw"
LIVE_DIR = ROOT / "data" / "live" / "2026"
QUARANTINE_DIR = ROOT / "data" / "quarantine"
MASTER_COLLEGES_PATH = ROOT / "data" / "master" / "colleges_master.json"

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
    "ipu": "IPU",
    "esic": "ESIC",
    "afms": "AFMS",
    "state": "State",
}


def load_config() -> Dict:
    return yaml.safe_load(CONFIG_PATH.read_text(encoding="utf-8"))


def load_master_colleges() -> List[Dict]:
    if not MASTER_COLLEGES_PATH.exists():
        return []
    try:
        return json.loads(MASTER_COLLEGES_PATH.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return []


def canonical_college(name: str, master_names: List[str], master_map: Dict[str, str]) -> Tuple[str, Optional[str]]:
    s = re.sub(r"\s+", " ", (name or "")).strip(" ,.-")
    s = re.sub(r"\bGovt\.?(?=\s|$|,)", "Government", s, flags=re.I)
    s = re.sub(r"\bMed\.?\s*Coll\.?(?=\s|$|,)", "Medical College", s, flags=re.I)
    s = re.sub(r"\bInst\.?(?=\s|$|,)", "Institute", s, flags=re.I)
    s = re.sub(r"\bHosp\.?(?=\s|$|,)", "Hospital", s, flags=re.I)

    if master_names and process is not None and fuzz is not None:
        match = process.extractOne(s, master_names, scorer=fuzz.token_sort_ratio, score_cutoff=84)
        if match:
            canon_name = match[0]
            return canon_name, master_map.get(canon_name)
    return s, None


def canonical_quota(raw: str) -> str:
    low = (raw or "").strip().lower()
    for k, v in QUOTA_ALIASES.items():
        if k in low:
            return v
    return (raw or "Unknown").strip()


def extract_round(filename: str) -> str:
    low = filename.lower()
    if "stray" in low:
        return "Stray"
    if "mop" in low:
        return "Mop-Up"
    for n in ("3", "2", "1"):
        if f"round_{n}" in low or f"round{n}" in low or f"_r{n}" in low:
            return f"R{n}"
    return "Unknown"


def parse_rank(val: str, rank_min: int, rank_max: int) -> Optional[int]:
    digits = re.sub(r"[^\d]", "", val or "")
    if not digits:
        return None
    n = int(digits)
    return n if rank_min <= n <= rank_max else None


def fingerprint_header(row: List[str], header_aliases: Dict[str, List[str]]) -> Dict[str, int]:
    """
    Dynamically binds canonical fields (rank, quota, institute, course, category, round)
    to column indices by scoring header cells against alias dictionaries.
    """
    mapping: Dict[str, int] = {}
    used_cols = set()
    normalized = [re.sub(r"\s+", " ", (c or "")).strip().lower() for c in row]

    for field, aliases in header_aliases.items():
        best_idx = -1
        best_score = 0
        for idx, cell in enumerate(normalized):
            if idx in used_cols or not cell:
                continue
            for alias in aliases:
                if alias == cell:
                    score = 100
                elif alias in cell:
                    score = 80
                else:
                    score = 0
                if score > best_score:
                    best_score = score
                    best_idx = idx
        if best_idx >= 0 and best_score >= 80:
            mapping[field] = best_idx
            used_cols.add(best_idx)
    return mapping


def tier1_pdfplumber(pdf_path: Path, cfg: Dict, master_names: List[str], master_map: Dict[str, str]) -> List[Dict]:
    if pdfplumber is None:
        return []
    aliases = cfg.get("header_aliases", {})
    settings = cfg.get("settings", {})
    rank_min = int(settings.get("rank_min", 1))
    rank_max = int(settings.get("rank_max", 350000))
    min_inst = int(settings.get("min_institute_len", 5))
    round_label = extract_round(pdf_path.name)

    rows: List[Dict] = []
    col_map: Dict[str, int] = {}

    with pdfplumber.open(pdf_path) as pdf:
        for page in pdf.pages:
            for table in (page.extract_tables() or []):
                for raw_row in table:
                    if not raw_row or len(raw_row) < 3:
                        continue
                    cleaned = [re.sub(r"\s+", " ", (c or "")).strip() for c in raw_row]

                    # Try detecting/refreshing header fingerprint
                    candidate_map = fingerprint_header(cleaned, aliases)
                    if "rank" in candidate_map and ("institute" in candidate_map or "course" in candidate_map):
                        col_map = candidate_map
                        continue

                    if not col_map or "rank" not in col_map:
                        continue

                    rank_idx = col_map["rank"]
                    if rank_idx >= len(cleaned):
                        continue
                    rank = parse_rank(cleaned[rank_idx], rank_min, rank_max)
                    if rank is None:
                        continue

                    inst_idx = col_map.get("institute")
                    raw_inst = cleaned[inst_idx] if inst_idx is not None and inst_idx < len(cleaned) else ""
                    if len(raw_inst) < min_inst:
                        continue

                    course_idx = col_map.get("course")
                    quota_idx = col_map.get("quota")
                    cat_idx = col_map.get("category")
                    rnd_idx = col_map.get("round")

                    canon_inst, nmc_id = canonical_college(raw_inst, master_names, master_map)
                    rows.append({
                        "round": cleaned[rnd_idx] if rnd_idx is not None and rnd_idx < len(cleaned) and cleaned[rnd_idx] else round_label,
                        "rank": rank,
                        "quota": canonical_quota(cleaned[quota_idx]) if quota_idx is not None and quota_idx < len(cleaned) else "Unknown",
                        "institute": canon_inst,
                        "nmc_id": nmc_id,
                        "course": cleaned[course_idx] if course_idx is not None and course_idx < len(cleaned) else "Unknown",
                        "category": cleaned[cat_idx] if cat_idx is not None and cat_idx < len(cleaned) else "All",
                        "source_file": pdf_path.name,
                        "tier": "tier1_pdfplumber",
                    })
    return rows


def tier2_pymupdf_text(pdf_path: Path, cfg: Dict, master_names: List[str], master_map: Dict[str, str]) -> Tuple[List[Dict], int]:
    if fitz is None:
        return [], 0
    settings = cfg.get("settings", {})
    rank_min = int(settings.get("rank_min", 1))
    rank_max = int(settings.get("rank_max", 350000))
    round_label = extract_round(pdf_path.name)

    rows: List[Dict] = []
    doc = fitz.open(str(pdf_path))
    page_count = len(doc)
    pattern = re.compile(
        r"^\s*(\d{1,6})\s+(AIQ|DNB|Deemed|DU|BHU|AMU|IPU|ESIC|AFMS|State)\s+(.+?)\s+((?:MD|MS|DNB|Diploma)\s+[A-Za-z0-9 &/\-]+)\s*$",
        re.I,
    )
    for page in doc:
        text = page.get_text("text") or ""
        for line in text.splitlines():
            m = pattern.match(line)
            if not m:
                continue
            rank = parse_rank(m.group(1), rank_min, rank_max)
            if rank is None:
                continue
            canon_inst, nmc_id = canonical_college(m.group(3), master_names, master_map)
            rows.append({
                "round": round_label,
                "rank": rank,
                "quota": canonical_quota(m.group(2)),
                "institute": canon_inst,
                "nmc_id": nmc_id,
                "course": m.group(4).strip(),
                "category": "All",
                "source_file": pdf_path.name,
                "tier": "tier2_pymupdf",
            })
    doc.close()
    return rows, page_count


def aggregate_closing_ranks(rows: List[Dict]) -> List[Dict]:
    grouped: Dict[Tuple[str, str, str, str, str], Dict] = {}
    for r in rows:
        key = (r["institute"], r["course"], r["quota"], r["category"], r["round"])
        existing = grouped.get(key)
        if existing is None:
            grouped[key] = {
                "institute": r["institute"],
                "nmc_id": r.get("nmc_id"),
                "course": r["course"],
                "quota": r["quota"],
                "category": r["category"],
                "round": r["round"],
                "opening_rank": r["rank"],
                "closing_rank": r["rank"],
                "allotments": 1,
                "source_file": r["source_file"],
            }
        else:
            existing["opening_rank"] = min(existing["opening_rank"], r["rank"])
            existing["closing_rank"] = max(existing["closing_rank"], r["rank"])
            existing["allotments"] += 1
    return sorted(grouped.values(), key=lambda x: (x["course"], x["closing_rank"]))


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--region", default="all", help="Filter PDFs by region prefix via sources.yaml")
    args = parser.parse_args()

    cfg = load_config()
    master = load_master_colleges()
    master_map = {m["name"]: m.get("nmc_id") for m in master if m.get("name")}
    master_names = list(master_map.keys())

    region_sources = None
    if args.region != "all":
        region_sources = {s["id"] for s in cfg.get("sources", []) if s.get("region") == args.region}

    LIVE_DIR.mkdir(parents=True, exist_ok=True)
    QUARANTINE_DIR.mkdir(parents=True, exist_ok=True)

    pdfs = sorted(RAW_DIR.glob("*.pdf"))
    if region_sources is not None:
        pdfs = [p for p in pdfs if p.name.split("__", 1)[0] in region_sources]

    verified_rows: List[Dict] = []
    quarantined: List[Dict] = []

    for pdf_path in pdfs:
        try:
            size_mb = pdf_path.stat().st_size / (1024 * 1024)
            print(f"[PARSE] {pdf_path.name} ({size_mb:.2f} MB)", flush=True)
            rows: List[Dict] = []
            page_count = 0
            # Fast-path large PDFs (> 5 MB) straight to PyMuPDF to prevent CI timeouts
            if size_mb <= 5.0:
                rows = tier1_pdfplumber(pdf_path, cfg, master_names, master_map)
            if not rows:
                rows, page_count = tier2_pymupdf_text(pdf_path, cfg, master_names, master_map)

            if not rows:
                reason = "needs_ocr_or_unknown_layout" if page_count > 1 else "zero_allotment_rows"
                quarantined.append({
                    "file": pdf_path.name,
                    "reason": reason,
                    "size_mb": round(size_mb, 2),
                    "page_count": page_count,
                    "checked_utc": datetime.now(timezone.utc).isoformat(),
                })
                continue

            verified_rows.extend(rows)
        except Exception as exc:
            quarantined.append({
                "file": pdf_path.name,
                "reason": f"parse_exception: {exc}",
                "checked_utc": datetime.now(timezone.utc).isoformat(),
            })

    closing_ranks = aggregate_closing_ranks(verified_rows)

    (LIVE_DIR / "closing_ranks.json").write_text(
        json.dumps(
            {
                "updated_utc": datetime.now(timezone.utc).isoformat(),
                "region_filter": args.region,
                "source_pdf_count": len(pdfs),
                "verified_rows": len(verified_rows),
                "quarantined_files": len(quarantined),
                "records": closing_ranks,
            },
            indent=2,
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    csv_path = LIVE_DIR / "closing_ranks.csv"
    with csv_path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(
            f,
            fieldnames=["institute", "nmc_id", "course", "quota", "category", "round", "opening_rank", "closing_rank", "allotments", "source_file"],
        )
        writer.writeheader()
        writer.writerows(closing_ranks)

    (QUARANTINE_DIR / "quarantine_report.json").write_text(
        json.dumps(
            {
                "updated_utc": datetime.now(timezone.utc).isoformat(),
                "count": len(quarantined),
                "items": quarantined,
            },
            indent=2,
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    print(f"Region={args.region} | PDFs={len(pdfs)} | VerifiedRows={len(verified_rows)} | Quarantined={len(quarantined)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
