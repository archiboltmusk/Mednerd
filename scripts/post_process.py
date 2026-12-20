"""Deterministic post-processing for verified Mednerd counselling data.

Runs automatically in GitHub Actions (auto_scrape.yml) right after `consolidate`
and before `scripts/build_summaries.py`, so every newly scraped round arrives:
  1. Tagged with canonical Indian state/UT names in `closing_ranks.json` (never guessed).
  2. Normalized for quota-column text bleed in `vacancies.json` (0 Unknown/blank).
"""
from __future__ import annotations

import json
import re
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LIVE_DIR = ROOT / "data" / "live" / "2026"
CR_PATH = LIVE_DIR / "closing_ranks.json"
VAC_PATH = LIVE_DIR / "vacancies.json"

CANONICAL_STATES = [
    ("The Dadra And Nagar Haveli And Daman And Diu", "Dadra & Nagar Haveli and Daman & Diu"),
    ("Dadra And Nagar Haveli And Daman And Diu", "Dadra & Nagar Haveli and Daman & Diu"),
    ("Dadra and Nagar Haveli", "Dadra & Nagar Haveli and Daman & Diu"),
    ("Andaman and Nicobar", "Andaman & Nicobar Islands"),
    ("Jammu And Kashmir", "Jammu & Kashmir"),
    ("Jammu and Kashmir", "Jammu & Kashmir"),
    ("Jammu & Kashmir", "Jammu & Kashmir"),
    ("Delhi (NCT)", "Delhi"),
    ("New Delhi", "Delhi"),
    ("NCT of Delhi", "Delhi"),
    ("Pondicherry", "Puducherry"),
    ("Orissa", "Odisha"),
    ("Uttaranchal", "Uttarakhand"),
    ("Andhra Pradesh", "Andhra Pradesh"),
    ("Arunachal Pradesh", "Arunachal Pradesh"),
    ("Assam", "Assam"),
    ("Bihar", "Bihar"),
    ("Chandigarh", "Chandigarh"),
    ("Chhattisgarh", "Chhattisgarh"),
    ("Delhi", "Delhi"),
    ("Goa", "Goa"),
    ("Gujarat", "Gujarat"),
    ("Haryana", "Haryana"),
    ("Himachal Pradesh", "Himachal Pradesh"),
    ("Jharkhand", "Jharkhand"),
    ("Karnataka", "Karnataka"),
    ("Kerala", "Kerala"),
    ("Ladakh", "Ladakh"),
    ("Madhya Pradesh", "Madhya Pradesh"),
    ("Maharashtra", "Maharashtra"),
    ("Manipur", "Manipur"),
    ("Meghalaya", "Meghalaya"),
    ("Mizoram", "Mizoram"),
    ("Nagaland", "Nagaland"),
    ("Odisha", "Odisha"),
    ("Puducherry", "Puducherry"),
    ("Punjab", "Punjab"),
    ("Rajasthan", "Rajasthan"),
    ("Sikkim", "Sikkim"),
    ("Tamil Nadu", "Tamil Nadu"),
    ("Telangana", "Telangana"),
    ("Tripura", "Tripura"),
    ("Uttar Pradesh", "Uttar Pradesh"),
    ("Uttarakhand", "Uttarakhand"),
    ("West Bengal", "West Bengal"),
]

STATE_PATTERNS = [
    (re.compile(rf"\b{re.escape(raw)}\b", re.IGNORECASE), canonical)
    for raw, canonical in CANONICAL_STATES
]
CANONICAL_SET = {c for _, c in CANONICAL_STATES}


def canonicalize_state(raw: str) -> str:
    """Return canonical Indian state/UT name if unambiguously present, else ''."""
    s = str(raw or "").strip()
    if not s:
        return ""
    if s in CANONICAL_SET:
        return s
    for pat, canonical in STATE_PATTERNS:
        if pat.search(s):
            return canonical
    return ""


def normalize_vacancy_quota(row: dict) -> str:
    """Clean NBEMS/Forces/BHU/University text bleed in vacancy quota column."""
    q = (row.get("quota") or "").strip()
    inst = row.get("institute") or ""
    br = row.get("branch") or ""
    blob = f"{inst} {br}"
    blob_upper = blob.upper()

    if q not in ("Unknown", ""):
        if q.startswith("(NBEMS"):
            return "DNB"
        if q.startswith("Forces Medical"):
            return "Armed Forces"
        if q.startswith("Muslim University"):
            return "AMU"
        if q.startswith("Minority Quota"):
            return "Deemed (Minority)"
        if q.startswith("Merit Seat"):
            return "Deemed"
        return q

    if "All India" in blob:
        return "AIQ"
    if "DNB Quota" in blob or "(NBEMS)" in blob:
        return "DNB"
    if "Self-Financed" in blob or "Merit Seat" in blob:
        return "Deemed"
    if "Non-Resident Indian" in blob or "NRI" in blob:
        return "NRI"
    if "Muslim University" in blob or "ALIGARH MUSLIM" in blob_upper:
        return "AMU"
    if "BANARAS HINDU UNIVERSITY" in blob_upper or "Banaras Hindu" in blob or "BHU" in blob:
        return "BHU"
    if "Delhi University" in blob or (
        "University Quota" in br
        and " IP " not in inst
        and "Indraprastha" not in inst
        and "Delhi" in inst
    ):
        return "DU"
    if "IP University" in blob or "Indraprastha" in blob or (
        "University Quota" in br and " IP " in inst
    ):
        return "IP University"
    if "Minority" in blob:
        return "Deemed (Minority)"
    if "Armed Forces" in blob or "Forces Medical" in blob:
        return "Armed Forces"
    return q or "Unknown"


def _build_unique_vac_state_map() -> tuple[dict[str, str], dict[str, str]]:
    """Build exact and 3-token prefix state maps from vacancies.json ONLY when 1 unique state exists."""
    if not VAC_PATH.exists():
        return {}, {}
    from collections import defaultdict
    vac_recs = json.loads(VAC_PATH.read_text(encoding="utf-8")).get("records", [])
    exact_sets: dict[str, set[str]] = defaultdict(set)
    pref_sets: dict[str, set[str]] = defaultdict(set)
    for v in vac_recs:
        st = canonicalize_state(v.get("state", ""))
        if not st:
            continue
        nm = re.sub(r"\(\d{5,7}\)", "", str(v.get("institute") or "").lower())
        nm = re.sub(r"[^a-z0-9]+", " ", nm).strip()
        if len(nm) >= 12:
            exact_sets[nm].add(st)
            toks = nm.split()
            if len(toks) >= 3:
                pref_sets[" ".join(toks[:3])].add(st)
    return (
        {k: next(iter(v)) for k, v in exact_sets.items() if len(v) == 1},
        {k: next(iter(v)) for k, v in pref_sets.items() if len(v) == 1},
    )


def post_process_closing_ranks() -> tuple[int, int, int]:
    if not CR_PATH.exists():
        return (0, 0, 0)
    data = json.loads(CR_PATH.read_text(encoding="utf-8"))
    recs = data.get("records", [])
    newly_tagged = 0
    vac_exact, vac_pref = _build_unique_vac_state_map()

    for r in recs:
        existing = canonicalize_state(r.get("state", ""))
        if existing:
            if r.get("state") != existing:
                r["state"] = existing
                newly_tagged += 1
            continue
        inferred = canonicalize_state(r.get("institute", ""))
        if not inferred:
            nm = re.sub(r"\(\d{5,7}\)", "", str(r.get("institute") or "").lower())
            nm = re.sub(r"[^a-z0-9]+", " ", nm).strip()
            if nm in vac_exact:
                inferred = vac_exact[nm]
            else:
                toks = nm.split()
                if len(toks) >= 3 and " ".join(toks[:3]) in vac_pref:
                    inferred = vac_pref[" ".join(toks[:3])]
        if inferred:
            r["state"] = inferred
            newly_tagged += 1
        elif r.get("state"):
            r["state"] = ""

    total_tagged = sum(1 for r in recs if r.get("state"))
    if newly_tagged:
        CR_PATH.write_text(json.dumps(data, separators=(",", ":"), ensure_ascii=False), encoding="utf-8")
    return (newly_tagged, total_tagged, len(recs))


def post_process_vacancies() -> tuple[int, int, int]:
    if not VAC_PATH.exists():
        return (0, 0, 0)
    data = json.loads(VAC_PATH.read_text(encoding="utf-8"))
    recs = data.get("records", [])
    changed = 0

    for r in recs:
        old = r.get("quota", "")
        new = normalize_vacancy_quota(r)
        if new != old:
            r["quota"] = new
            changed += 1

    unknown_left = sum(1 for r in recs if (r.get("quota") or "").strip() in ("Unknown", ""))
    if changed:
        VAC_PATH.write_text(json.dumps(data, separators=(",", ":"), ensure_ascii=False), encoding="utf-8")
    return (changed, unknown_left, len(recs))


def main() -> int:
    cr_changed, cr_tagged, cr_total = post_process_closing_ranks()
    vac_changed, vac_unknown, vac_total = post_process_vacancies()
    try:
        from enrich_canonical import main as enrich_main
        enrich_main()
    except Exception as exc:
        print(f"POST-PROCESS WARNING: enrich_canonical failed: {exc}")
    print(
        f"POST-PROCESS: closing_ranks={cr_total} (newly_tagged={cr_changed}, total_tagged={cr_tagged}) | "
        f"vacancies={vac_total} (quota_fixed={vac_changed}, unknown_remaining={vac_unknown})"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
