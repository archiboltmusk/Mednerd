#!/usr/bin/env python3
"""
Mednerd — Zero-PII Rank-Scan Seat-Blocker & Dual-Allotment Detector.

Compares official MCC (AIQ/DNB/Deemed) and State PG counselling allotment
PDFs or CSV/JSON exports strictly by All India Rank (AIR).

PRIVACY GUARANTEE:
  Candidate names, roll numbers, phone numbers, emails, and addresses are
  NEVER extracted, stored, or printed. Only (air_rank, board, round, quota,
  institute, branch, source_file) are retained.

Usage:
  pip install pdfplumber
  python3 scripts/rank_scan_seat_blocker.py \
      --aiq mcc_r1.pdf:R1 mcc_r2.pdf:R2 \
      --state wb_r1.pdf:WB:R1 tn_r2.pdf:TN:R2 \
      --out data/latest/seat_blocking_summary.json \
      --report data/latest/seat_blocking_report.md
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import re
import sys
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Tuple

try:
    import pdfplumber
except ImportError:
    pdfplumber = None  # JSON/CSV mode still works without pdfplumber


RANK_RE = re.compile(r"^\d{1,6}$")


def norm_text(val: str) -> str:
    return re.sub(r"\s+", " ", (val or "")).strip()


def norm_key(val: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", (val or "").lower()).strip()


def parse_spec(spec: str, is_aiq: bool) -> Tuple[str, str, str]:
    """Parse path:ROUND (for AIQ) or path:BOARD:ROUND (for State)."""
    parts = spec.split(":")
    if is_aiq:
        if len(parts) == 1:
            return parts[0], "AIQ", "R?"
        return ":".join(parts[:-1]), "AIQ", parts[-1].upper()
    if len(parts) == 2:
        return parts[0], parts[1].upper(), "R?"
    if len(parts) >= 3:
        return ":".join(parts[:-2]), parts[-2].upper(), parts[-1].upper()
    return spec, "STATE", "R?"


def load_records_from_pdf(pdf_path: str, board: str, round_name: str) -> List[Dict]:
    if pdfplumber is None:
        sys.stderr.write("pdfplumber not installed. Run: pip install pdfplumber\n")
        sys.exit(1)

    records: List[Dict] = []
    fname = os.path.basename(pdf_path)

    with pdfplumber.open(pdf_path) as pdf:
        for page in pdf.pages:
            tables = page.extract_tables() or []
            for table in tables:
                if not table:
                    continue
                for row in table:
                    if not row or len(row) < 4:
                        continue
                    cells = [norm_text(str(c)) if c is not None else "" for c in row]
                    # Locate AIR rank strictly as an integer in the first 3 columns
                    rank = None
                    rank_idx = -1
                    for idx in range(min(3, len(cells))):
                        candidate = cells[idx].replace(",", "").strip()
                        if RANK_RE.match(candidate):
                            val = int(candidate)
                            if 1 <= val <= 350000:
                                rank = val
                                rank_idx = idx
                                break
                    if rank is None:
                        continue

                    rest = [c for c in cells[rank_idx + 1 :] if c]
                    if len(rest) < 2:
                        continue
                    # Heuristic for standard MCC/State layouts:
                    # [quota, institute, course, ...] OR [institute, course, ...]
                    if len(rest) >= 3:
                        quota, institute, branch = rest[0], rest[1], rest[2]
                    else:
                        quota, institute, branch = board, rest[0], rest[1]

                    # Skip header-like noise or roll numbers mistakenly matching short institutes
                    if len(institute) < 4 or "institute" in institute.lower():
                        continue

                    records.append({
                        "air": rank,
                        "board": board,
                        "round": round_name,
                        "quota": quota[:60],
                        "institute": institute[:140],
                        "branch": branch[:90],
                        "source_file": fname,
                    })
    return records


def load_records_from_structured(path: str, board: str, round_name: str) -> List[Dict]:
    """Load non-PII records from CSV or JSON exports (ignores name/roll/email/phone fields)."""
    p = Path(path)
    fname = p.name
    raw_rows: List[Dict] = []

    if p.suffix.lower() == ".json":
        payload = json.loads(p.read_text(encoding="utf-8"))
        if isinstance(payload, dict):
            raw_rows = payload.get("records") or payload.get("rows") or payload.get("data") or []
        elif isinstance(payload, list):
            raw_rows = payload
    elif p.suffix.lower() == ".csv":
        with p.open("r", encoding="utf-8-sig", newline="") as f:
            raw_rows = list(csv.DictReader(f))
    else:
        return load_records_from_pdf(path, board, round_name)

    records: List[Dict] = []
    for row in raw_rows:
        lower = {str(k).strip().lower(): norm_text(str(v)) for k, v in row.items() if v is not None}
        rank_raw = (
            lower.get("air")
            or lower.get("all india rank")
            or lower.get("neet rank")
            or lower.get("neet_pg_rank")
            or lower.get("rank")
            or ""
        ).replace(",", "")
        if not RANK_RE.match(rank_raw):
            continue
        rank = int(rank_raw)
        if not (1 <= rank <= 350000):
            continue
        institute = (
            lower.get("institute")
            or lower.get("allotted institute")
            or lower.get("college")
            or lower.get("hospital")
            or ""
        )
        branch = (
            lower.get("branch")
            or lower.get("course")
            or lower.get("subject")
            or lower.get("specialty")
            or ""
        )
        quota = lower.get("quota") or lower.get("allotted quota") or board
        r_name = lower.get("round") or round_name
        if not institute:
            continue
        records.append({
            "air": rank,
            "board": board,
            "round": r_name.upper(),
            "quota": quota[:60],
            "institute": institute[:140],
            "branch": branch[:90],
            "source_file": fname,
        })
    return records


def analyze_overlaps(records: List[Dict]) -> Dict:
    by_air: Dict[int, List[Dict]] = defaultdict(list)
    for rec in records:
        by_air[rec["air"]].append(rec)

    dual_board_cases: List[Dict] = []
    same_seat_repeats: List[Dict] = []
    college_overlap_counts: Counter = Counter()
    branch_overlap_counts: Counter = Counter()
    board_pair_counts: Counter = Counter()

    for air in sorted(by_air.keys()):
        entries = by_air[air]
        boards = sorted({e["board"] for e in entries})
        seat_keys = [(e["board"], e["round"], norm_key(e["institute"]), norm_key(e["branch"])) for e in entries]

        if len(boards) >= 2:
            # Dual AIQ + State or multi-state overlap
            flags = ["DUAL_BOARD_ALLOTMENT"]
            if "AIQ" in boards:
                flags.append("AIQ_AND_STATE")
            dual_board_cases.append({
                "air": air,
                "boards": boards,
                "flags": flags,
                "allotments": entries,
            })
            for i in range(len(boards)):
                for j in range(i + 1, len(boards)):
                    board_pair_counts[f"{boards[i]} + {boards[j]}"] += 1
            seen_col = set()
            seen_br = set()
            for e in entries:
                ck = (e["institute"], e["board"])
                if ck not in seen_col:
                    college_overlap_counts[f"{e['institute']} ({e['board']})"] += 1
                    seen_col.add(ck)
                if e["branch"] and e["branch"] not in seen_br:
                    branch_overlap_counts[e["branch"]] += 1
                    seen_br.add(e["branch"])

        # Same exact seat repeated across multiple rounds on the same board
        by_board_seat: Dict[Tuple[str, str, str], List[str]] = defaultdict(list)
        for board, rnd, inst_k, br_k in seat_keys:
            by_board_seat[(board, inst_k, br_k)].append(rnd)
        for (board, _, _), rnds in by_board_seat.items():
            uniq_rnds = sorted(set(rnds))
            if len(uniq_rnds) >= 2:
                sample = next(e for e in entries if e["board"] == board)
                same_seat_repeats.append({
                    "air": air,
                    "board": board,
                    "rounds": uniq_rnds,
                    "institute": sample["institute"],
                    "branch": sample["branch"],
                })

    return {
        "schema_version": "1.0",
        "privacy_guarantee": "Rank-only analysis. Zero candidate names, roll numbers, emails, or phones stored.",
        "generated_utc": datetime.now(timezone.utc).isoformat(),
        "stats": {
            "total_allotment_rows": len(records),
            "unique_ranks_scanned": len(by_air),
            "dual_board_overlap_ranks": len(dual_board_cases),
            "same_seat_repeat_ranks": len(same_seat_repeats),
            "top_board_pairs": dict(board_pair_counts.most_common(10)),
            "top_affected_colleges": [
                {"college": k, "overlap_ranks": v} for k, v in college_overlap_counts.most_common(20)
            ],
            "top_affected_branches": [
                {"branch": k, "overlap_ranks": v} for k, v in branch_overlap_counts.most_common(15)
            ],
        },
        "dual_board_overlaps": dual_board_cases[:500],
        "same_seat_repeats": same_seat_repeats[:500],
    }


def render_markdown_report(summary: Dict) -> str:
    st = summary["stats"]
    lines = [
        "# Mednerd Rank-Scan Seat-Blocker Report (Zero-PII)",
        "",
        f"- **Generated (UTC):** {summary['generated_utc']}",
        f"- **Allotment rows scanned:** {st['total_allotment_rows']}",
        f"- **Unique AIR ranks:** {st['unique_ranks_scanned']}",
        f"- **Dual-board overlap ranks (potential blocking/churn):** {st['dual_board_overlap_ranks']}",
        f"- **Same-seat multi-round repeats:** {st['same_seat_repeat_ranks']}",
        "",
        "> Privacy note: Only All India Rank, board, round, quota, college, and branch are processed. Zero candidate names or personal identifiers are stored.",
        "",
    ]
    if st["top_affected_colleges"]:
        lines.append("## Most-Affected Colleges (Overlap Ranks)")
        lines.append("| College (Board) | Overlap Ranks |")
        lines.append("| :--- | ---: |")
        for item in st["top_affected_colleges"][:15]:
            lines.append(f"| {item['college']} | {item['overlap_ranks']} |")
        lines.append("")
    if st["top_affected_branches"]:
        lines.append("## Most-Affected Branches")
        lines.append("| Branch | Overlap Ranks |")
        lines.append("| :--- | ---: |")
        for item in st["top_affected_branches"][:10]:
            lines.append(f"| {item['branch']} | {item['overlap_ranks']} |")
        lines.append("")
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description="Zero-PII NEET-PG AIQ vs State Rank-Scan Seat-Blocker Detector")
    parser.add_argument("--aiq", nargs="*", default=[], help="AIQ PDF/CSV/JSON specs: path:ROUND")
    parser.add_argument("--state", nargs="*", default=[], help="State PDF/CSV/JSON specs: path:BOARD:ROUND")
    parser.add_argument("--out", default="data/latest/seat_blocking_summary.json", help="Output JSON path")
    parser.add_argument("--report", default="", help="Optional Markdown report output path")
    args = parser.parse_args()

    if not args.aiq and not args.state:
        parser.error("Provide at least one file via --aiq or --state.")

    all_records: List[Dict] = []
    for spec in args.aiq:
        path, board, rnd = parse_spec(spec, is_aiq=True)
        all_records.extend(load_records_from_structured(path, board, rnd))
    for spec in args.state:
        path, board, rnd = parse_spec(spec, is_aiq=False)
        all_records.extend(load_records_from_structured(path, board, rnd))

    summary = analyze_overlaps(all_records)
    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8")

    if args.report:
        rep_path = Path(args.report)
        rep_path.parent.mkdir(parents=True, exist_ok=True)
        rep_path.write_text(render_markdown_report(summary), encoding="utf-8")

    st = summary["stats"]
    print(
        f"Scanned {st['total_allotment_rows']} rows ({st['unique_ranks_scanned']} unique ranks) | "
        f"Dual-board overlaps: {st['dual_board_overlap_ranks']} | "
        f"Same-seat repeats: {st['same_seat_repeat_ranks']} | "
        f"Saved: {args.out}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
