#!/usr/bin/env python3
"""
Mednerd MCC / State Allotment PDF-to-JSON Parser
Usage:
  pip install pdfplumber
  python3 scripts/parse_mcc_pdf.py allotment_round1.pdf > seats.json
Then paste seats.json into Mednerd -> "Import MCC Data".
"""
import json
import sys
from collections import defaultdict

try:
    import pdfplumber
except ImportError:
    sys.stderr.write("Install pdfplumber first: pip install pdfplumber\n")
    sys.exit(1)


def parse_allotment_pdf(pdf_path: str):
    closing_ranks = defaultdict(int)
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
                    if rank > closing_ranks[key]:
                        closing_ranks[key] = rank

    output = []
    for (institute, course, quota), closing_air in sorted(closing_ranks.items(), key=lambda x: x[1]):
        output.append({
            "college": institute,
            "state": "India",
            "branch": course,
            "degree": "DNB" if "DNB" in course.upper() else "MD/MS",
            "quota": "Deemed" if "DEEMED" in quota.upper() else ("DNB" if "DNB" in quota.upper() else "AIQ"),
            "closingAIR": closing_air,
            "annualFee": 0,
            "stipendY1": 0,
            "bondYears": 0,
            "bondPenalty": 0
        })
    return output


if __name__ == "__main__":
    if len(sys.argv) < 2:
        sys.stderr.write("Usage: python3 parse_mcc_pdf.py <allotment.pdf>\n")
        sys.exit(1)
    print(json.dumps(parse_allotment_pdf(sys.argv[1]), indent=2))
