#!/usr/bin/env python3
"""
Mednerd v3 MCC / State Allotment PDF-to-JSON Parser
Outputs directly in data/seats.json schema (supports R1/R2/R3 merging).

Usage:
  pip install pdfplumber
  python3 scripts/parse_mcc_pdf.py allotment_r2.pdf --round R2 --out data/seats.json
"""
import argparse
import json
import os
import sys
from collections import defaultdict

try:
    import pdfplumber
except ImportError:
    sys.stderr.write("Install pdfplumber first: pip install pdfplumber\n")
    sys.exit(1)


def slugify(text: str) -> str:
    return "".join(c.lower() if c.isalnum() else "-" for c in text).strip("-")[:48]


def parse_allotment_pdf(pdf_path: str, round_name: str = "R2"):
    closing_ranks = defaultdict(int)
    seat_counts = defaultdict(int)

    with pdfplumber.open(pdf_path) as pdf:
        for page in pdf.pages:
            tables = page.extract_tables() or []
            for table in tables:
                for row in table:
                    if not row or len(row) < 5:
                        continue
                    cells = [c.strip().replace("\n", " ") if c else "" for c in row]
                    rank_str = cells[1].replace(",", "")
                    if not rank_str.isdigit():
                        continue
                    rank = int(rank_str)
                    quota, institute, course = cells[2], cells[3], cells[4]
                    key = (institute, course, quota)
                    seat_counts[key] += 1
                    if rank > closing_ranks[key]:
                        closing_ranks[key] = rank

    output = []
    for (institute, course, quota), closing_air in sorted(closing_ranks.items(), key=lambda x: x[1]):
        q_norm = "Deemed" if "DEEMED" in quota.upper() else ("DNB" if "DNB" in quota.upper() else "AIQ")
        deg = "Diploma" if "DIPLOMA" in course.upper() else ("DNB" if "DNB" in course.upper() else "MD/MS")
        record = {
            "id": slugify(f"{institute}-{course}-{q_norm}"),
            "college": institute,
            "city": "",
            "state": "India",
            "branch": course,
            "degree": deg,
            "quota": q_norm,
            "seats": seat_counts[(institute, course, quota)],
            "seatIncrease": 0,
            "closingR1": closing_air if round_name == "R1" else None,
            "closingR2": closing_air if round_name == "R2" else None,
            "closingR3": closing_air if round_name == "R3" else None,
            "closing2025": None,
            "closingAIR": closing_air,
            "annualFee": 0,
            "stipendY1": 0,
            "stipendY2": 0,
            "stipendY3": 0,
            "bondYears": 0,
            "bondPenalty": 0,
            "seatLeavingPenalty": 0,
            "inServiceEligible": q_norm == "AIQ",
            "sourceNote": f"Parsed from {os.path.basename(pdf_path)} ({round_name})"
        }
        output.append(record)
    return output


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Parse MCC/State PG allotment PDF to Mednerd JSON")
    parser.add_argument("pdf", help="Path to allotment PDF")
    parser.add_argument("--round", default="R2", choices=["R1", "R2", "R3"], help="Counselling round")
    parser.add_argument("--out", default="", help="Optional output JSON path")
    args = parser.parse_args()

    data = parse_allotment_pdf(args.pdf, args.round)
    payload = json.dumps(data, indent=2)
    if args.out:
        os.makedirs(os.path.dirname(args.out) or ".", exist_ok=True)
        with open(args.out, "w", encoding="utf-8") as f:
            f.write(payload)
        print(f"Wrote {len(data)} records to {args.out}")
    else:
        print(payload)
