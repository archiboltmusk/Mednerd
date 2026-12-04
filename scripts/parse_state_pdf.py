#!/usr/bin/env python3
"""
Mednerd State DME Allotment PDF-to-JSON Parser
Supports WBMCC (WB), CET Cell (MH), KEA (KA), TN Health (TN), DGME (UP), RUHS (RJ).
Outputs data/state_seats.json for Mednerd's lazy-loaded State Quota dataset.

Usage:
  python3 scripts/parse_state_pdf.py wb_r2.pdf --state "West Bengal" --round R2 --out data/state_seats.json
"""
import argparse
import json
import os
import re
import sys
from collections import defaultdict

try:
    import pdfplumber
except ImportError:
    sys.stderr.write("Install pdfplumber first: pip install pdfplumber\n")
    sys.exit(1)

STATE_DEFAULTS = {
    "West Bengal": (18000, 61635, 65607, 69579, 3, 3000000, 500000),
    "Maharashtra": (142000, 82000, 85000, 88000, 1, 5000000, 1000000),
    "Karnataka": (115000, 55000, 60000, 65000, 1, 5000000, 1000000),
    "Tamil Nadu": (50000, 55645, 58000, 60000, 2, 4000000, 1000000),
    "Uttar Pradesh": (54000, 96000, 99000, 102000, 2, 4000000, 500000),
    "Rajasthan": (65000, 82000, 86000, 90000, 2, 15000000, 500000),
    "Delhi": (35000, 113472, 116736, 120535, 1, 2000000, 500000),
}


def slugify(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", (text or "").lower()).strip("-")[:56]


def detect_subquota(text: str) -> str:
    u = (text or "").upper()
    if "IN-SERVICE" in u or "INSERVICE" in u or "WBHS" in u or "SERVICE" in u:
        return "In-Service"
    if "NRI" in u:
        return "NRI"
    if "MGMT" in u or "MANAGEMENT" in u or "PRIVATE" in u:
        return "Management"
    return "State Merit"


def parse_state_pdf(pdf_path: str, state_name: str, round_name: str = "R2"):
    closing_ranks = defaultdict(int)
    seat_counts = defaultdict(int)
    cat_cutoffs = defaultdict(dict)

    with pdfplumber.open(pdf_path) as pdf:
        for page in pdf.pages:
            tables = page.extract_tables() or []
            for table in tables:
                for row in table:
                    if not row or len(row) < 4:
                        continue
                    cells = [c.strip().replace("\n", " ") if c else "" for c in row]
                    rank = None
                    for c in cells[:4]:
                        clean = c.replace(",", "")
                        if clean.isdigit() and 1 <= int(clean) <= 250000:
                            rank = int(clean)
                            break
                    if not rank:
                        continue

                    # Heuristic extraction for institute, course, quota/category across state PDF formats
                    joined = " | ".join(cells)
                    sub_q = detect_subquota(joined)
                    institute = next((c for c in cells if len(c) > 12 and any(k in c.lower() for k in ["medical", "hospital", "college", "institute"])), cells[2] if len(cells) > 2 else "State Institute")
                    course = next((c for c in cells if any(k in c.lower() for k in ["m.d.", "m.s.", "md ", "ms ", "diploma", "dnb"])), cells[3] if len(cells) > 3 else "PG Seat")

                    key = (institute, course, sub_q)
                    seat_counts[key] += 1
                    if rank > closing_ranks[key]:
                        closing_ranks[key] = rank

                    cat_u = joined.upper()
                    for cat_lbl, kws in [("General", ["UR", "OPEN", "GEN"]), ("OBC", ["OBC"]), ("EWS", ["EWS"]), ("SC", ["SC"]), ("ST", ["ST"])]:
                        if any(re.search(rf"\b{kw}\b", cat_u) for kw in kws):
                            prev = cat_cutoffs[key].get(cat_lbl)
                            if prev is None or rank > prev:
                                cat_cutoffs[key][cat_lbl] = rank
                            break

    fee, s1, s2, s3, by, bp, quit_p = STATE_DEFAULTS.get(state_name, (55000, 65000, 68000, 71000, 1, 2000000, 500000))
    output = []
    for (institute, course, sub_q), closing_air in sorted(closing_ranks.items(), key=lambda x: x[1]):
        deg = "Diploma" if "DIPLOMA" in course.upper() else ("DNB" if "DNB" in course.upper() else "MD/MS")
        is_private = sub_q in ("Management", "NRI")
        output.append({
            "id": slugify(f"state-{state_name}-{institute}-{course}-{sub_q}"),
            "college": f"{institute} ({sub_q})",
            "city": "",
            "state": state_name,
            "branch": course,
            "degree": deg,
            "quota": "State",
            "subQuota": sub_q,
            "seats": seat_counts[(institute, course, sub_q)],
            "seatIncrease": 0,
            "r3ClearVacancy": 0,
            "closingR1": closing_air if round_name == "R1" else None,
            "closingR2": closing_air if round_name == "R2" else None,
            "closingR3": closing_air if round_name == "R3" else None,
            "closing2025": None,
            "closingAIR": closing_air,
            "catCutoffs": cat_cutoffs[(institute, course, sub_q)],
            "annualFee": 2200000 if is_private else fee,
            "stipendY1": 45000 if is_private else s1,
            "stipendY2": 48000 if is_private else s2,
            "stipendY3": 51000 if is_private else s3,
            "bondYears": 0 if is_private else by,
            "bondPenalty": 0 if is_private else bp,
            "seatLeavingPenalty": quit_p,
            "inServiceEligible": sub_q == "In-Service" or not is_private,
            "sourceNote": f"{state_name} State DME ({round_name}) · {sub_q}"
        })
    return output


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Parse State DME PG allotment PDF to Mednerd JSON")
    parser.add_argument("pdf", help="Path to State DME allotment PDF")
    parser.add_argument("--state", required=True, help="State name (e.g. 'West Bengal', 'Maharashtra')")
    parser.add_argument("--round", default="R2", choices=["R1", "R2", "R3"])
    parser.add_argument("--out", default="data/state_seats.json")
    args = parser.parse_args()

    records = parse_state_pdf(args.pdf, args.state, args.round)
    existing = []
    if os.path.exists(args.out):
        try:
            with open(args.out, "r", encoding="utf-8") as f:
                existing = [r for r in json.load(f) if r.get("state") != args.state]
        except Exception:
            existing = []
    merged = existing + records
    os.makedirs(os.path.dirname(args.out) or ".", exist_ok=True)
    with open(args.out, "w", encoding="utf-8") as f:
        json.dump(merged, f, separators=(",", ":"), ensure_ascii=False)
    print(f"Wrote {len(records)} {args.state} records (total {len(merged)}) to {args.out}")
