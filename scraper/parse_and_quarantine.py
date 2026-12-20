"""
Ultra-fast PyMuPDF parser with header-fingerprinting and zero-trust quarantine gate
for Indian PG medical counselling PDFs (driven by scraper/sources.yaml).

Speed rule:
  - PDFs <= 25 pages: PyMuPDF find_tables() + header fingerprinting
  - PDFs > 25 pages: Pure C text extraction (processes 1,700+ pages in ~3 seconds)
    so no GitHub Actions job ever times out on giant MCC allotment PDFs.

Outputs:
  - data/live/2026/closing_ranks.json (only verified passing parses)
  - data/quarantine/quarantine_report.json (quarantined files + sample_text diagnostics)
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
    import pymupdf
except ImportError:
    pymupdf = None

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

MAX_TABLE_PAGES = 25

NON_PG_CONTENT_PAT = re.compile(
    r"(?:ugmac\d*|mq_mbbs|gq_mbbs|ug_mbbs|ug-ayush|\b(?:bams|bhms|bums|b\.f\.sc|b\.v\.sc|fisheries|veterinary|b\.sc\.\s*ag|multi\s+purpose\s+hospital\s+worker|medical\s+record\s+science|26mhw|26dmr)\b)",
    re.I,
)

CAT_BASE_MAP = {
    "OPEN": "UR/OPEN",
    "OP": "UR/OPEN",
    "UR": "UR/OPEN",
    "GN": "UR/OPEN",
    "GENERAL": "UR/OPEN",
    "OBC": "OBC",
    "BC": "OBC",
    "EWS": "EWS",
    "EW": "EWS",
    "SC": "SC",
    "ST": "ST",
    "ALL": "All",
}


def normalize_category(raw: str) -> str:
    s = re.sub(r"\s+", " ", (raw or "")).strip()
    if not s:
        return "All"
    up = s.upper()
    if up in ("ALL", "UNKNOWN"):
        return "All" if up == "ALL" else up
    parts = up.split()
    is_pwd = False
    if len(parts) >= 2 and parts[-1] in ("PWD", "PH"):
        is_pwd = True
        base_tok = parts[0]
    elif len(parts) >= 2 and parts[-1] == "NO":
        base_tok = parts[0]
    else:
        base_tok = parts[0] if parts[0] in CAT_BASE_MAP and len(parts) == 1 else up
    norm_base = CAT_BASE_MAP.get(base_tok, base_tok)
    return f"{norm_base} PwD" if is_pwd else norm_base

QUOTA_ALIASES = {
    "all india": "AIQ",
    "aiq": "AIQ",
    "deemed": "Deemed",
    "management": "Deemed",
    "paid seats": "Deemed",
    "mng": "Deemed",
    "dnb": "DNB",
    "du": "DU",
    "delhi university": "DU",
    "bhu": "BHU",
    "amu": "AMU",
    "ipu": "IPU",
    "esic": "ESIC",
    "afms": "AFMS",
    "non-resident": "NRI",
    "nri": "NRI",
    "muslim minority": "Deemed (Minority)",
    "jain minority": "Deemed (Minority)",
    "central university": "Central Univ",
    "state": "State",
}

COURSE_PREFIX_CANON = [
    (re.compile(r"^M\.D\.\s*General$", re.I), "M.D. General Medicine"),
    (re.compile(r"^M\.S\.\s*General$", re.I), "M.S. General Surgery"),
    (re.compile(r"^M\.S\.\s*Obstetrics(?:\s+and)?$", re.I), "M.S. Obstetrics & Gynaecology"),
    (re.compile(r"^M\.D\.\s*Community$", re.I), "M.D. Community Medicine"),
    (re.compile(r"^M\.D\.\s*Dermatology,?$", re.I), "M.D. Dermatology, Venereology & Leprosy"),
    (re.compile(r"^M\.D\.\s*Emergency$", re.I), "M.D. Emergency Medicine"),
    (re.compile(r"^M\.D\.\s*Forensic$", re.I), "M.D. Forensic Medicine"),
    (re.compile(r"^M\.D\.\s*Physical$", re.I), "M.D. Physical Medicine & Rehabilitation"),
    (re.compile(r"^M\.D\.\s*Respiratory$", re.I), "M.D. Respiratory Medicine"),
    (re.compile(r"^M\.D\.\s*Radiation$", re.I), "M.D. Radiation Oncology"),
    (re.compile(r"^M\.D\.\s*Nuclear$", re.I), "M.D. Nuclear Medicine"),
    (re.compile(r"^M\.D\.\s*Transfusion$", re.I), "M.D. Transfusion Medicine"),
    (re.compile(r"^M\.D\.\s*Hospital$", re.I), "M.D. Hospital Administration"),
    (re.compile(r"^M\.D\.\s*Family$", re.I), "M.D. Family Medicine"),
    (re.compile(r"^M\.D\.\s*Palliative$", re.I), "M.D. Palliative Medicine"),
    (re.compile(r"^M\.D\.\s*Immuno(?:\s+Haematology)?$", re.I), "M.D. Immuno Haematology & Blood Transfusion"),
    (re.compile(r"^\(NBEMS\)\s*GENERAL$", re.I), "DNB General Medicine"),
    (re.compile(r"^\(NBEMS\)\s*RADIO$", re.I), "DNB Radio-Diagnosis"),
    (re.compile(r"^\(NBEMS\)\s*RESPIRATORY$", re.I), "DNB Respiratory Medicine"),
    (re.compile(r"^\(NBEMS\)\s*NUCLEAR$", re.I), "DNB Nuclear Medicine"),
    (re.compile(r"^\(NBEMS\)\s*OBSTETRICS$", re.I), "DNB Obstetrics & Gynaecology"),
    (re.compile(r"^\(NBEMS\)\s*ORTHOPAEDICS$", re.I), "DNB Orthopaedics"),
    (re.compile(r"^\(NBEMS\)\s*PAEDIATRICS$", re.I), "DNB Paediatrics"),
    (re.compile(r"^\(NBEMS\)\s*ANAESTHESIOLOGY$", re.I), "DNB Anaesthesiology"),
    (re.compile(r"^\(NBEMS\)\s*DERMATOLOGY$", re.I), "DNB Dermatology"),
    (re.compile(r"^\(NBEMS\)\s*OPHTHALMOLOGY$", re.I), "DNB Ophthalmology"),
    (re.compile(r"^\(NBEMS\)\s*PATHOLOGY$", re.I), "DNB Pathology"),
    (re.compile(r"^\(NBEMS\)\s*PSYCHIATRY$", re.I), "DNB Psychiatry"),
    (re.compile(r"^\(NBEMS\)\s*EMERGENCY$", re.I), "DNB Emergency Medicine"),
]


def normalize_course(raw: str) -> str:
    c = re.sub(r"\s+", " ", (raw or "")).strip(" ,.-")
    c = re.sub(r"\s+(?:Reported|Not\s+Reported|Upgraded|Retained|Did\s+not).*$", "", c, flags=re.I).strip(" ,.-")
    for pat, full in COURSE_PREFIX_CANON:
        if pat.match(c):
            return full
    return c


def clean_institute(raw: str) -> str:
    s = re.sub(r"\s+", " ", (raw or "")).strip(" ,.-")
    s = re.sub(r"^(?:DNB\s+)?Quota\s+", "", s, flags=re.I).strip(" ,.-")
    # If an earlier Round 1 block bled in before "Reported All India / DNB Quota / Deemed", keep the rightmost part
    if re.search(r"\b(?:Reported|Upgraded|Retained|Did\s+not\s+opt)\b", s, re.I):
        parts = re.split(r"\b(?:All\s+India(?:\s+Quota)?|DNB\s+(?:Post\s+MBBS\s+)?Quota|Deemed(?:/Paid\s+Seats\s+Quota)?|Delhi\s+University\s+Quota|IP\s+University(?:\s+Quota)?)\b", s, flags=re.I)
        if len(parts) >= 2 and len(parts[-1].strip(" ,.-")) >= 5:
            s = parts[-1].strip(" ,.-")
    s = re.sub(r"\s+(?:Reported|Not\s+Reported|Upgraded|Retained)$", "", s, flags=re.I).strip(" ,.-")
    return s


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
    if "extended" in low and "stray" in low:
        return "Ext-Stray"
    if "special" in low and "stray" in low:
        return "Sp-Stray"
    if "stray" in low:
        return "Stray"
    if "mop" in low:
        return "Mop-Up"
    for tok, lbl in [("round-iii", "R3"), ("round_iii", "R3"), ("3rd", "R3"), ("round-ii", "R2"), ("round_ii", "R2"), ("2nd", "R2"), ("round-i", "R1"), ("round_i", "R1"), ("1st", "R1")]:
        if tok in low:
            return lbl
    for n in ("3", "2", "1"):
        if f"round_{n}" in low or f"round{n}" in low or f"round-{n}" in low or f"_r{n}" in low or f"_p{n}" in low:
            return f"R{n}"
    return "Unknown"


def parse_rank(val: str, rank_min: int, rank_max: int) -> Optional[int]:
    txt = (val or "").strip()
    if not txt or len(txt) > 10:
        return None
    digits = re.sub(r"[^\d]", "", txt)
    if not digits:
        return None
    n = int(digits)
    return n if rank_min <= n <= rank_max else None


def fingerprint_header(row: List[str], header_aliases: Dict[str, List[str]]) -> Dict[str, int]:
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


def extract_round_from_text(text: str, fallback: str) -> str:
    if fallback != "Unknown":
        return fallback
    low = (text or "").lower()
    if "extended stray" in low or "extended-stray" in low:
        return "Ext-Stray"
    if "special stray" in low:
        return "Sp-Stray"
    if "stray" in low:
        return "Stray"
    if "mop-up" in low or "mop up" in low:
        return "Mop-Up"
    m = re.search(r"allotment\s*-?\s*202\d\s*round[\s\-]+(\d)", low)
    if m:
        return f"R{m.group(1)}"
    m2 = re.search(r"\bround[\s\-]+([123])\b", low)
    if m2:
        return f"R{m2.group(1)}"
    m3 = re.search(r"\bround[\s\-]+(iii|ii|i)\b", low)
    if m3:
        return {"i": "R1", "ii": "R2", "iii": "R3"}[m3.group(1)]
    m4 = re.search(r"\b(1st|2nd|3rd)\s+round\b", low)
    if m4:
        return {"1st": "R1", "2nd": "R2", "3rd": "R3"}[m4.group(1)]
    return fallback


def _group_words_by_axis(items: List[Tuple[float, float, str]], row_tol: float = 3.0) -> List[str]:
    """Group (row_coord, col_coord, text) tuples into left-to-right lines."""
    if not items:
        return []
    items.sort(key=lambda t: (round(t[0] / row_tol), t[1]))
    lines: List[str] = []
    cur_r: Optional[float] = None
    cur_tokens: List[str] = []
    for r, _c, txt in items:
        if cur_r is None or abs(r - cur_r) <= row_tol:
            if cur_r is None:
                cur_r = r
            cur_tokens.append(txt)
        else:
            lines.append(" ".join(cur_tokens))
            cur_r = r
            cur_tokens = [txt]
    if cur_tokens:
        lines.append(" ".join(cur_tokens))
    return lines


def reconstruct_visual_lines(page, y_tol: float = 3.0) -> List[str]:
    """
    Group PyMuPDF word tuples into true visual reading lines (pure C, ultra fast).
    Handles landscape/90°-rotated MCC allotment tables automatically:
      1) Checks page.rotation and applies rotation_matrix if non-zero.
      2) Falls back to pivoting (row=x, col=-y) if text columns were flattened horizontally
         (e.g. 'Remarks Retained Retained...' or 'option 0 0 0...').
    """
    words = page.get_text("words") or []
    if not words:
        return []

    rot = getattr(page, "rotation", 0) or 0
    if rot and pymupdf is not None:
        try:
            rmat = page.rotation_matrix
            transformed = []
            for w in words:
                pt = pymupdf.Point(w[0], w[1]) * rmat
                transformed.append((pt.y, pt.x, w[4]))
            return _group_words_by_axis(transformed, y_tol)
        except Exception:
            pass

    lines = _group_words_by_axis([(w[1], w[0], w[4]) for w in words], y_tol)
    # Detect 90°/270° rotated content stream where page.rotation reports 0
    probe = " ".join(lines[:15]).lower()
    if (
        re.search(r"\bremarks\s+retained\s+retained\b", probe)
        or re.search(r"\boption\s+0\s+0\s+0\b", probe)
        or re.search(r"\bgeneral\s+general\s+general\b", probe)
        or re.search(r"\bopen\s+open\s+open\b", probe)
    ):
        # Pivot: x0 is the row coordinate, -y0 reads left-to-right (SNo -> Rank -> ... -> Remarks)
        return _group_words_by_axis([(w[0], -w[1], w[4]) for w in words], y_tol)
    return lines


def extract_fast_text_rows(doc, round_label: str, source_file: str, rank_min: int, rank_max: int, master_names: List[str], master_map: Dict[str, str]) -> List[Dict]:
    """
    Ultra-fast text extraction for large (25–2,000 page) MCC/State allotment PDFs.
    Reconstructs visual lines in pure C from get_text("words") (no ONNX layout model).
    Handles both single-round rows and Round 2 upgrade rows with an optional Roll No.
    """
    rows: List[Dict] = []

    quota_group = (
        r"(All\s+India(?:\s+Quota)?|AIQ|"
        r"DNB\s+(?:Post\s+MBBS\s+)?Quota|DNB(?:\s+Post\s+MBBS)?|"
        r"Deemed(?:/Paid\s+Seats(?:\s+Quota)?|\s+Universit(?:y|ies))?|"
        r"Management(?:/Paid\s+Seats(?:\s+Quota)?)?|Paid\s+Seats(?:\s+Quota)?|MNG|"
        r"Muslim\s+Minority(?:\s+Quota)?|Jain\s+Minority(?:\s+Quota)?|"
        r"Central\s+Universit(?:y|ies)(?:\s+Quota)?|"
        r"Delhi\s+University(?:\s+Quota)?|DU\s+Quota|DU|"
        r"Banaras\s+Hindu\s+University|BHU|"
        r"Aligarh\s+Muslim\s+University|AMU|"
        r"IP\s+University(?:\s+Quota)?|IPU|"
        r"ESIC(?:\s+Quota)?|AFMS|Armed\s+Forces(?:\s+Medical\s+Services)?|"
        r"Open\s+Seat(?:\s+Quota)?|"
        r"Non[- ]Resident\s+Indian(?:\s+Quota)?|NRI(?:\s+Quota)?|"
        r"Internal\s+PG\s+Quota|State\s+Quota|State)"
    )
    course_group = (
        r"(\(NBEMS\)\s*[A-Za-z][A-Za-z0-9 &/\-\.,]{2,55}?|"
        r"(?:M\.?D\.?|M\.?S\.?|DIPLOMA)\s*(?:\([^)]+\)|[A-Za-z][A-Za-z0-9 &/\-\.,]{2,65}?)|"
        r"DNB(?!\s+Quota)\s+(?:\([^)]+\)|[A-Za-z][A-Za-z0-9 &/\-\.,]{2,55}?))"
    )
    # Matches: [SNo] Rank [RollNo] Quota Institute Course [trailing remarks/categories...]
    line_pat = re.compile(
        rf"^\s*(?:\d{{1,6}}\s+)?(\d{{1,6}})\s+(?:\d{{6,12}}\s+)?"
        rf"{quota_group}\s+(.{{5,240}}?)\s+{course_group}"
        rf"(?:\s+(.*))?$",
        re.I,
    )
    cat_pat = re.compile(r"\b(Open(?:\s+(?:PwD|PH))?|UR(?:/OPEN)?(?:\s+(?:PwD|PH))?|OP(?:\s+(?:PwD|PH))?|OBC(?:\s+(?:PwD|PH))?|BC(?:\s+(?:PwD|PH))?|EWS(?:\s+(?:PwD|PH))?|EW(?:\s+(?:PwD|PH))?|SC(?:\s+(?:PwD|PH))?|ST(?:\s+(?:PwD|PH))?|GN)\b", re.I)

    # First try flat line-by-line (handles single-row PDFs) and fall back to stream-collapsed rows
    # for tables where wrapped institute names span multiple visual lines.
    row_start_pat = re.compile(r"^\s*\d{1,6}\s+\d{1,6}\s+(?:\d{6,12}\s+)?")
    is_mcc_allotment = False
    if len(doc) > 0:
        head_txt = " ".join(
            (doc[i].get_text("text") or "")[:1200] for i in range(min(2, len(doc)))
        )
        round_label = extract_round_from_text(head_txt, round_label)
        is_mcc_allotment = "allotment" in head_txt.lower() and "rank" in head_txt.lower()

    for page in doc:
        lines = reconstruct_visual_lines(page)
        if not lines:
            continue

        # Merge continuation lines onto the active SNo+Rank row for multi-line wrapped cells
        merged_records: List[str] = []
        if is_mcc_allotment:
            buf = ""
            for ln in lines:
                clean = re.sub(r"\s+", " ", ln).strip()
                if not clean:
                    continue
                if row_start_pat.match(clean):
                    if buf:
                        merged_records.append(buf)
                    buf = clean
                elif buf and not re.match(r"^(?:Page\s+\d+|NEET-PG\s+Counselling|SNo\s+Rank)", clean, re.I):
                    buf += " " + clean
            if buf:
                merged_records.append(buf)
        else:
            merged_records = [re.sub(r"\s+", " ", ln).strip() for ln in lines if len(ln.strip()) >= 18]

        for rec in merged_records:
            # For Round 2 upgrade sheets, prefer the rightmost Quota+Institute+Course if a second
            # allotment block exists after Remarks.
            m = line_pat.search(rec)
            if not m:
                continue
            rank = parse_rank(m.group(1), rank_min, rank_max)
            if rank is None:
                continue
            quota_raw = m.group(2)
            raw_inst = m.group(3).strip(" ,.-")
            course_raw = m.group(4).strip()
            tail = (m.group(5) or "").strip()

            # Check if tail contains a second allotment (e.g. Round 2 upgraded seat).
            # Emit BOTH the earlier Round 1 allotment AND the upgraded Round 2 seat so
            # Mednerd can show real R1 -> R2 rank progression with zero extra PDFs.
            prev_seat = None
            if tail:
                upg_m = re.search(rf"{quota_group}\s+(.{{5,240}}?)\s+{course_group}(?:\s+(.*))?$", tail, re.I)
                if upg_m:
                    prev_inst_clean = clean_institute(raw_inst)
                    prev_course_clean = normalize_course(course_raw)
                    bad_course_rx = r"(?:\b(?:SC|ST|OBC|EWS|UR|OPEN|PWD)\s+(?:SC|ST|OBC|EWS|UR|OPEN|PWD)\b|\(NBEMS\)\s*(?:Not|Open|OBC|EWS|SC|ST|UR|GN|General\s+Category)\b|^(?:M\.D\.|M\.S\.|DNB)\s*(?:SC|ST|OBC|EWS|UR|OPEN|All|Not)\b)"
                    if len(prev_inst_clean) >= 5 and "quota" not in prev_course_clean.lower() and not re.search(bad_course_rx, prev_course_clean, re.I):
                        prev_canon, prev_id = canonical_college(prev_inst_clean, master_names, master_map)
                        prev_round = "R1" if round_label == "R2" else ("R2" if round_label == "R3" else "Prev")
                        if prev_round in ("R1", "R2"):
                            prev_seat = (prev_canon, prev_course_clean)
                            rows.append({
                                "round": prev_round,
                                "rank": rank,
                                "quota": canonical_quota(quota_raw),
                                "institute": prev_canon,
                                "nmc_id": prev_id,
                                "course": prev_course_clean,
                                "category": "All",
                                "source_file": source_file,
                            })
                    quota_raw = upg_m.group(1)
                    raw_inst = upg_m.group(2).strip(" ,.-")
                    course_raw = upg_m.group(3).strip()
                    tail = (upg_m.group(4) or "").strip()

            raw_inst = clean_institute(raw_inst)
            course_clean = normalize_course(course_raw)
            if (
                len(raw_inst) < 5
                or "quota" in course_clean.lower()
                or re.search(r"(?:\b(?:SC|ST|OBC|EWS|UR|OPEN|PWD)\s+(?:SC|ST|OBC|EWS|UR|OPEN|PWD)\b|\(NBEMS\)\s*(?:Not|Open|OBC|EWS|SC|ST|UR|GN|General\s+Category)\b|^(?:M\.D\.|M\.S\.|DNB)\s*(?:SC|ST|OBC|EWS|UR|OPEN|All|Not)\b)", course_clean, re.I)
            ):
                continue
            cats = cat_pat.findall(tail) if tail else []
            alloted_cat = normalize_category(cats[0]) if cats else "All"

            canon_inst, nmc_id = canonical_college(raw_inst, master_names, master_map)
            rows.append({
                "round": round_label,
                "rank": rank,
                "quota": canonical_quota(quota_raw),
                "institute": canon_inst,
                "nmc_id": nmc_id,
                "course": course_clean,
                "category": alloted_cat,
                "source_file": source_file,
                "tier": "pymupdf_fast_words",
            })
    return rows


def parse_pdf(pdf_path: Path, cfg: Dict, master_names: List[str], master_map: Dict[str, str]) -> Tuple[List[Dict], int, str]:
    if pymupdf is None:
        return [], 0, ""

    aliases = cfg.get("header_aliases", {})
    settings = cfg.get("settings", {})
    rank_min = int(settings.get("rank_min", 1))
    rank_max = int(settings.get("rank_max", 350000))
    min_inst = int(settings.get("min_institute_len", 5))
    round_label = extract_round(pdf_path.name)

    doc = pymupdf.open(str(pdf_path))
    page_count = len(doc)
    sample_text = ""

    try:
        sp = doc[min(1, page_count - 1)] if page_count > 0 else None
        if sp is not None:
            vlines = reconstruct_visual_lines(sp)
            joined_v = " | ".join(re.sub(r"\s+", " ", ln).strip() for ln in vlines[:18] if ln.strip())
            rot_tag = f"[rot={getattr(sp, 'rotation', 0)}] "
            sample_text = (rot_tag + (joined_v or re.sub(r"\s+", " ", sp.get_text("text") or "").strip()))[:1600]
        if page_count > 0:
            p0_text = re.sub(r"\s+", " ", doc[0].get_text("text") or "").strip()[:800]
            if NON_PG_CONTENT_PAT.search(p0_text) or NON_PG_CONTENT_PAT.search(sample_text):
                doc.close()
                return [], page_count, f"[NON_PG_SKIPPED] {sample_text[:300] or p0_text[:300]}"
    except Exception:
        pass

    rows: List[Dict] = []

    # FAST PATH: Large PDFs (> 25 pages) skip ML find_tables() entirely
    if page_count > MAX_TABLE_PAGES:
        rows = extract_fast_text_rows(doc, round_label, pdf_path.name, rank_min, rank_max, master_names, master_map)
        doc.close()
        return rows, page_count, sample_text

    # SMALL PDFs (<= 25 pages): table extraction + header fingerprinting
    col_map: Dict[str, int] = {}
    for page_idx in range(page_count):
        page = doc[page_idx]
        try:
            tables = page.find_tables()
            table_list = tables.tables if tables else []
        except Exception:
            table_list = []

        for tbl in table_list:
            try:
                raw_rows = tbl.extract() or []
            except Exception:
                continue
            for raw_row in raw_rows:
                if not raw_row or len(raw_row) < 3:
                    continue
                cleaned = [re.sub(r"\s+", " ", (c or "")).strip() for c in raw_row]

                candidate = fingerprint_header(cleaned, aliases)
                if "rank" in candidate and ("institute" in candidate or "course" in candidate):
                    col_map = candidate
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
                    "category": normalize_category(cleaned[cat_idx]) if cat_idx is not None and cat_idx < len(cleaned) else "All",
                    "source_file": pdf_path.name,
                    "tier": "pymupdf_find_tables",
                })

    if not rows:
        rows = extract_fast_text_rows(doc, round_label, pdf_path.name, rank_min, rank_max, master_names, master_map)

    doc.close()
    return rows, page_count, sample_text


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



MCC_STATES = (
    r"Andhra Pradesh|Arunachal Pradesh|Assam|Bihar|Chandigarh|Chhattisgarh|"
    r"The Dadra And Nagar Haveli And Daman And Diu|"
    r"Dadra And Nagar Haveli And Daman And Diu|Dadra and Nagar Haveli|"
    r"Delhi\s*\(NCT\)|Delhi|Goa|Gujarat|Haryana|Himachal Pradesh|"
    r"Jammu And Kashmir|Jammu and Kashmir|Jharkhand|Karnataka|Kerala|Ladakh|"
    r"Madhya Pradesh|Maharashtra|Manipur|Meghalaya|Mizoram|Nagaland|Odisha|"
    r"Puducherry|Punjab|Rajasthan|Sikkim|Tamil Nadu|Telangana|Tripura|"
    r"Uttar Pradesh|Uttarakhand|West Bengal"
)

VAC_HEADER_KEYS = {
    "state": "statename",
    "itype": "institutetype",
    "institute": "institute",
    "quota": "quota",
    "branch": "branch",
    "category": "category",
    "seats": "totalseats",
}


def _extract_vac_year(head_txt: str, filename: str) -> str:
    m = re.search(r"pg\s+counselling\s+(202\d)", head_txt, re.I)
    if m:
        return m.group(1)
    m2 = re.search(r"(202\d)\d{4}", filename)
    return m2.group(1) if m2 else "2026"


def _find_vac_col_bounds(words: List[Tuple]) -> Optional[Tuple[float, List[Tuple[str, float]]]]:
    """Locate the header line containing StateName..TotalSeats and return (header_y, [(col, x_start), ...])."""
    by_y: Dict[int, List[Tuple]] = {}
    for w in words:
        by_y.setdefault(round(w[1] / 3.0), []).append(w)
    for _yb, row_words in sorted(by_y.items()):
        found: Dict[str, float] = {}
        for w in row_words:
            low = w[4].strip().lower()
            for col, token in VAC_HEADER_KEYS.items():
                if low == token and col not in found:
                    found[col] = w[0]
        if len(found) >= 6 and "institute" in found and "branch" in found and "seats" in found:
            ordered = sorted(found.items(), key=lambda kv: kv[1])
            hdr_y = sum(w[1] for w in row_words) / len(row_words)
            return hdr_y, ordered
    return None


def _assign_vac_col(x_mid: float, bounds: List[Tuple[str, float]]) -> str:
    chosen = bounds[0][0]
    for col, x_start in bounds:
        # Slight -4pt tolerance so wrapped text flush with the header edge lands in its own column
        if x_mid >= x_start - 4.0:
            chosen = col
    return chosen


def parse_vacancy_pdf(pdf_path: Path) -> Tuple[List[Dict], Dict[str, str]]:
    """
    Parse MCC Clear/Virtual Vacancy and Newly Added Seats PDFs using exact
    header X-coordinate column buckets (handles 3-line vertically centered wrapped
    Institute & Branch cells across AIQ, DNB/NBEMS, Deemed, DU, and IPU).
    """
    if pymupdf is None:
        return [], {}
    doc = pymupdf.open(str(pdf_path))
    if len(doc) == 0:
        doc.close()
        return [], {}

    head_txt = " ".join((doc[i].get_text("text") or "")[:1400] for i in range(min(2, len(doc))))
    low_head = head_txt.lower()
    if "statename" not in low_head or "totalseats" not in low_head:
        doc.close()
        return [], {}

    if "virtual vacancy" in low_head:
        vac_type = "Virtual Vacancy"
    elif "newly added" in low_head:
        vac_type = "Newly Added"
    else:
        vac_type = "Clear Vacancy"
    round_lbl = extract_round_from_text(head_txt, extract_round(pdf_path.name))
    year_lbl = _extract_vac_year(head_txt, pdf_path.name)

    vac_rows: List[Dict] = []
    discovered_ids: Dict[str, str] = {}
    cached_bounds: Optional[List[Tuple[str, float]]] = None

    for page in doc:
        words = page.get_text("words") or []
        if not words:
            continue

        hdr_info = _find_vac_col_bounds(words)
        if hdr_info is not None:
            hdr_y, cached_bounds = hdr_info
            body_words = [w for w in words if w[1] > hdr_y + 4.0]
        elif cached_bounds is not None:
            body_words = [w for w in words if w[1] > 40.0]
        else:
            continue

        if not body_words or cached_bounds is None:
            continue

        # Find row anchor Y-coordinates from the TotalSeats column (integer 1..999)
        anchors: List[float] = []
        for w in body_words:
            col = _assign_vac_col((w[0] + w[2]) / 2.0, cached_bounds)
            if col == "seats" and re.fullmatch(r"\d{1,3}", w[4].strip()):
                y_mid = (w[1] + w[3]) / 2.0
                if not anchors or abs(y_mid - anchors[-1]) > 5.0:
                    anchors.append(y_mid)
        if not anchors:
            continue

        anchors.sort()
        # Split vertical bands at the midpoint between consecutive seat anchors
        bands: List[Tuple[float, float]] = []
        for i, ay in enumerate(anchors):
            top = -1.0 if i == 0 else (anchors[i - 1] + ay) / 2.0
            bot = 1e6 if i == len(anchors) - 1 else (ay + anchors[i + 1]) / 2.0
            bands.append((top, bot))

        buckets: List[Dict[str, List[Tuple[float, float, str]]]] = [
            {col: [] for col, _ in cached_bounds} for _ in anchors
        ]

        # Binary-search-like linear pointer since body_words can be sorted by y
        body_words.sort(key=lambda w: (w[1] + w[3]) / 2.0)
        idx = 0
        for w in body_words:
            y_mid = (w[1] + w[3]) / 2.0
            # Skip page footer text like "Page 12 of 686"
            if re.match(r"^Page$", w[4]) and idx == len(bands) - 1 and y_mid > anchors[-1] + 28.0:
                continue
            while idx < len(bands) - 1 and y_mid >= bands[idx][1]:
                idx += 1
            col = _assign_vac_col((w[0] + w[2]) / 2.0, cached_bounds)
            buckets[idx][col].append((w[1], w[0], w[4]))

        for b in buckets:
            def join_col(cname: str) -> str:
                toks = b.get(cname, [])
                if not toks:
                    return ""
                toks.sort(key=lambda t: (round(t[0] / 3.0), t[1]))
                return re.sub(r"\s+", " ", " ".join(t[2] for t in toks)).strip()

            seats_s = join_col("seats")
            if not re.fullmatch(r"\d{1,3}", seats_s):
                continue
            st = join_col("state")
            inst_raw = join_col("institute")
            quota_raw = join_col("quota")
            branch_raw = join_col("branch")
            cat_raw = join_col("category")

            if not st or not inst_raw or not branch_raw:
                continue

            # Drop any accidental footer bleed from the last row on the page
            inst_raw = re.sub(r"\s+Page\s+\d+\s+of\s+\d+.*$", "", inst_raw, flags=re.I).strip(" ,.-")
            branch_raw = re.sub(r"\s+Page\s+\d+\s+of\s+\d+.*$", "", branch_raw, flags=re.I).strip(" ,.-")

            mcc_id_m = re.search(r"\((\d{5,7})\)", inst_raw)
            mcc_id = mcc_id_m.group(1) if mcc_id_m else None
            inst_clean = re.sub(
                r"^(?:\((?:DNB|NCT|Govt\.?|Pvt\.?)\)\s*)+(?:PG\s+)?",
                "",
                inst_raw,
                flags=re.I,
            ).strip(" ,.-")

            # Normalize category like "OP NO" / "EW PH" / "BC NO" -> "UR/OPEN", "EWS PwD", "OBC"
            cat_clean = normalize_category(cat_raw)

            if mcc_id and len(inst_clean) >= 5 and len(inst_clean) <= 220:
                discovered_ids[inst_clean] = mcc_id

            bleed_m = re.search(r"\b((?:M\.D\.|M\.S\.|DNB|DIPLOMA|\(NBEMS).*)$", quota_raw, re.I)
            if bleed_m and not quota_raw.strip().upper().startswith("DNB"):
                bleed = bleed_m.group(1).strip()
                quota_raw = quota_raw[:bleed_m.start()].strip(" ,.-")
                branch_raw = f"{bleed} {branch_raw}".strip()
            quota_norm = canonical_quota(quota_raw)
            if quota_norm.lower() in ("merit seat", "paid seat", "deemed/paid seats", "management"):
                quota_norm = "Deemed"
            elif "university quota" in quota_raw.lower():
                quota_norm = "DU" if "delhi" in st.lower() else "Central/Univ"
            vac_rows.append({
                "year": year_lbl,
                "state": st,
                "institute": inst_clean,
                "mcc_id": mcc_id,
                "quota": quota_norm,
                "branch": branch_raw,
                "category": cat_clean,
                "total_seats": int(seats_s),
                "vacancy_type": vac_type,
                "round": round_lbl,
                "source_file": pdf_path.name,
            })

    doc.close()
    return vac_rows, discovered_ids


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
    vacancy_rows: List[Dict] = []
    discovered_master: Dict[str, str] = {}
    quarantined: List[Dict] = []

    for pdf_path in pdfs:
        try:
            size_mb = pdf_path.stat().st_size / (1024 * 1024)
            print(f"[PARSE] {pdf_path.name} ({size_mb:.2f} MB)", flush=True)
            # First check if this is a clean horizontal MCC Clear/Virtual Vacancy matrix
            v_rows, v_ids = parse_vacancy_pdf(pdf_path)
            if v_rows:
                print(f"[VACANCY OK] {pdf_path.name} -> {len(v_rows)} rows, {len(v_ids)} institute IDs", flush=True)
                vacancy_rows.extend(v_rows)
                discovered_master.update(v_ids)
                continue

            rows, page_count, sample_text = parse_pdf(pdf_path, cfg, master_names, master_map)

            if not rows:
                reason = "needs_ocr_or_unknown_layout" if page_count > 1 else "zero_allotment_rows"
                quarantined.append({
                    "file": pdf_path.name,
                    "reason": reason,
                    "size_mb": round(size_mb, 2),
                    "page_count": page_count,
                    "sample_text": sample_text,
                    "checked_utc": datetime.now(timezone.utc).isoformat(),
                })
                continue

            print(f"[OK] {pdf_path.name} (p={page_count}) -> {len(rows)} rows", flush=True)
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

    if vacancy_rows:
        (LIVE_DIR / "vacancies.json").write_text(
            json.dumps(
                {
                    "updated_utc": datetime.now(timezone.utc).isoformat(),
                    "region_filter": args.region,
                    "total_records": len(vacancy_rows),
                    "records": vacancy_rows,
                },
                indent=2,
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
    if discovered_master:
        MASTER_COLLEGES_PATH.parent.mkdir(parents=True, exist_ok=True)
        existing_map = {m["name"]: m.get("nmc_id") for m in master if m.get("name")}
        for name, mid in discovered_master.items():
            existing_map[name] = existing_map.get(name) or mid
        by_id: Dict[str, str] = {}
        def _name_score(n: str):
            bad = (50 if re.match(r"^[#\d,/\-\s]+", n) else 0) + (20 if re.search(r"\b(?:email|gmail|@|opp\.?|ward|plot|survey|near)\b", n, re.I) else 0) + (30 if len(n) < 12 else 0)
            return (bad, len(n))
        for k, v in existing_map.items():
            mid = str(v or "").strip()
            if not mid:
                continue
            if mid not in by_id or _name_score(k) < _name_score(by_id[mid]):
                by_id[mid] = k
        MASTER_COLLEGES_PATH.write_text(
            json.dumps([{"name": n, "nmc_id": mid} for mid, n in sorted(by_id.items(), key=lambda kv: kv[1])], indent=2, ensure_ascii=False),
            encoding="utf-8",
        )

    print(f"Region={args.region} | PDFs={len(pdfs)} | VerifiedRows={len(verified_rows)} | VacancyRows={len(vacancy_rows)} | Quarantined={len(quarantined)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
