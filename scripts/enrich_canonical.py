"""Canonicalize Mednerd branch names, college names, and ownership (Govt/Pvt/Central/etc.).

Hybrid ₹0 design:
  1. Deterministic exact map for all known MCC/NBEMS branch strings (never guesses bare fragments).
  2. Rule-based college name cleaner & ownership classifier backed by verified MCC/vacancies signals.
  3. Optional cached AI enrichment (only when GEMINI_API_KEY is set in env) that runs ONLY on
     unseen raw strings not yet cached in `data/master/alias_cache.json`.
     Low-confidence (<0.85) or unresolved items stay `Unknown` and are logged to
     `data/quarantine/review_names.json` for audit.
"""
from __future__ import annotations

import json
import os
import re
import urllib.request
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LIVE_DIR = ROOT / "data" / "live" / "2026"
MASTER_DIR = ROOT / "data" / "master"
QUARANTINE_DIR = ROOT / "data" / "quarantine"

CR_PATH = LIVE_DIR / "closing_ranks.json"
VAC_PATH = LIVE_DIR / "vacancies.json"
MASTER_PATH = MASTER_DIR / "colleges_master.json"
CACHE_PATH = MASTER_DIR / "alias_cache.json"
REVIEW_PATH = QUARANTINE_DIR / "review_names.json"

# Exact map of verified MCC/NBEMS course strings -> clean display label.
# Ambiguous truncated fragments ('(NBEMS)', 'Diploma in EWS', 'M.S. Seat', etc.) are
# intentionally NOT guessed here; they keep their raw label for review.
CANONICAL_BRANCH_MAP = {
    "(NBEMS) ANATOMY": "DNB Anatomy",
    "(NBEMS) CARDIO": "DNB Cardio-Vascular & Thoracic Surgery",
    "(NBEMS) COMMUNITY": "DNB Community Medicine",
    "(NBEMS) FAMILY": "DNB Family Medicine",
    "(NBEMS) FORENSIC": "DNB Forensic Medicine",
    "(NBEMS) GERIATRIC": "DNB Geriatric Medicine",
    "(NBEMS) HOSPITAL": "DNB Hospital Administration",
    "(NBEMS) NEURO": "DNB Neurosurgery",
    "(NBEMS) PAEDIATRIC": "DNB Paediatric Surgery",
    "(NBEMS) PALLIATIVE": "DNB Palliative Medicine",
    "(NBEMS) PHYSICAL": "DNB Physical Medicine & Rehabilitation",
    "(NBEMS) PHYSIOLOGY": "DNB Physiology",
    "(NBEMS) PLASTIC": "DNB Plastic & Reconstructive Surgery",
    "(NBEMS) RADIATION": "DNB Radiation Oncology",
    "DNB Emergency Medicine": "DNB Emergency Medicine",
    "DNB General Medicine": "DNB General Medicine",
    "DNB Nuclear Medicine": "DNB Nuclear Medicine",
    "DNB Obstetrics & Gynaecology": "DNB Obstetrics & Gynaecology",
    "DNB Paediatrics": "DNB Paediatrics",
    "DNB Pathology": "DNB Pathology",
    "DNB Psychiatry": "DNB Psychiatry",
    "DNB Radio-Diagnosis": "DNB Radio-Diagnosis",
    "DNB Respiratory Medicine": "DNB Respiratory Medicine",
    "Diploma in Clinical": "Diploma in Clinical Pathology",
    "Diploma in Diabetology": "Diploma in Diabetology",
    "Diploma in Forensic": "Diploma in Forensic Medicine",
    "Diploma in Health": "Diploma in Health Administration",
    "Diploma in Immuno": "Diploma in Immuno-Haematology & Blood Transfusion",
    "Diploma in Obstetrics": "Diploma in Obstetrics & Gynaecology",
    "Diploma in Ophthalmology": "Diploma in Ophthalmology",
    "Diploma in Orthopaedics": "Diploma in Orthopaedics",
    "Diploma in Paediatrics": "Diploma in Paediatrics",
    "Diploma in Psychiatry": "Diploma in Psychiatry",
    "Diploma in Public": "Diploma in Public Health",
    "Diploma in Radiation": "Diploma in Radiation Medicine",
    "Diploma in Radiodiagnosis": "Diploma in Radio-Diagnosis",
    "Diploma in Sport": "Diploma in Sports Medicine",
    "Diploma in Tuberculosis": "Diploma in Tuberculosis & Chest Diseases",
    "M.D. Anaesthesiology": "MD Anaesthesiology",
    "M.D. Anatomy": "MD Anatomy",
    "M.D. Aviation": "MD Aviation Medicine",
    "M.D. Bio-Chemistry": "MD Biochemistry",
    "M.D. Community Medicine": "MD Community Medicine",
    "M.D. Dermatology, Venereology & Leprosy": "MD Dermatology (DVL)",
    "M.D. Emergency Medicine": "MD Emergency Medicine",
    "M.D. Family Medicine": "MD Family Medicine",
    "M.D. Forensic Medicine": "MD Forensic Medicine",
    "M.D. General Medicine": "MD General Medicine",
    "M.D. Geriatrics": "MD Geriatrics",
    "M.D. Hospital Administration": "MD Hospital Administration",
    "M.D. Immuno Haematology & Blood Transfusion": "MD Immuno-Haematology & Blood Transfusion",
    "M.D. Laboratory": "MD Laboratory Medicine",
    "M.D. Master": "MD Hospital Administration",
    "M.D. Microbiology": "MD Microbiology",
    "M.D. Nuclear Medicine": "MD Nuclear Medicine",
    "M.D. Paediatrics": "MD Paediatrics",
    "M.D. Palliative Medicine": "MD Palliative Medicine",
    "M.D. Pathology": "MD Pathology",
    "M.D. Pharmacology": "MD Pharmacology",
    "M.D. Physical Medicine & Rehabilitation": "MD Physical Medicine & Rehabilitation",
    "M.D. Physiology": "MD Physiology",
    "M.D. Psychiatry": "MD Psychiatry",
    "M.D. Radiation Oncology": "MD Radiation Oncology",
    "M.D. Radio-Diagnosis": "MD Radio-Diagnosis",
    "M.D. Respiratory Medicine": "MD Respiratory Medicine",
    "M.D. Sports": "MD Sports Medicine",
    "M.D. Tropical": "MD Tropical Medicine",
    "M.D.(COMMUNITY": "MD Community Medicine",
    "M.S. General Surgery": "MS General Surgery",
    "M.S. Obstetrics & Gynaecology": "MS Obstetrics & Gynaecology",
    "M.S. Ophthalmology": "MS Ophthalmology",
    "M.S. Orthopaedics": "MS Orthopaedics",
    "M.S. Traumatology": "MS Traumatology & Surgery",
}

_BLEED_RE = re.compile(
    r"\s*(?:\(NBEMS(?:-DIPLOMA)?\)|Not Reported|Reported|Self-Financed|Merit Seat|"
    r"DNB Quota|Delhi University|IP University|All India Quota|All India|"
    r"Non-Resident Indian|Deemed(?:\s+University)?|Armed Forces).*$",
    re.IGNORECASE,
)
_LEADING_JUNK_RE = re.compile(r"^[#&,\-\s/0-9]+(?=[A-Za-z])")
_MCC_CODE_TAIL_RE = re.compile(r"\s*\(\d{5,7}\)\s*$")
_PIN_TAIL_RE = re.compile(r",?\s*(?:Pin\s*-?\s*)?\d{6}\s*$", re.IGNORECASE)

_CENTRAL_RE = re.compile(
    r"\b(AIIMS|All India Institute of Medical|PGIMER|JIPMER|NIMHANS|"
    r"Banaras Hindu University|\bBHU\b|Aligarh Muslim University|\bAMU\b|"
    r"Vardhman Mahavir|Safdarjung|ABVIMS|RML Hospital|Ram Manohar Lohia|"
    r"Lady Hardinge|Maulana Azad|\bUCMS\b|University College of Medical Sciences|"
    r"Regional Institute of Medical Sciences|RIMS Imphal|NEIGRIHMS|"
    r"Chittaranjan National Cancer|Central Institute of Psychiatry|"
    r"All India Institute of Hygiene|National Institute of Tuberculosis|"
    r"Sree Chitra Tirunal)\b",
    re.IGNORECASE,
)
_ARMED_RE = re.compile(
    r"\b(Armed Forces|AFMC|Command Hospital|Base Hospital|Army Hospital|"
    r"INHS|Air Force Hospital|Military Hospital|Research\s*&\s*Referral|R&R)\b",
    re.IGNORECASE,
)
_ESIC_RE = re.compile(r"\b(ESIC|ESI\s+PGIMSR|Employees'? State Insurance)\b", re.IGNORECASE)
_RAILWAY_RE = re.compile(r"\b(Railway|Divisional Railway|Southern Railway|Northern Railway|Western Railway|Eastern Railway|South Central Railway|Central Railway Hospital)\b", re.IGNORECASE)
_GOVT_RE = re.compile(
    r"\b(Government|Govt\.?|District Hospital|General Hospital|Civil Hospital|"
    r"Sub[- ]?Divisional Hospital|District Headquarters|Medical College Hospital|"
    r"State Medical|King George'?s Medical|KGMU|SMS Medical|Sawai Man Singh|"
    r"BJ Medical|B\.J\. Medical|Grant Medical|Seth G\.?S\.?|KEM Hospital|"
    r"Topiwala|BYL Nair|Lokmanya Tilak|Madras Medical|Stanley Medical|"
    r"Kilpauk|Calcutta Medical|IPGME&?R|Nil Ratan|R\.?G\.? Kar|"
    r"Bangalore Medical|Mysore Medical|Gandhi Medical|Osmania Medical|"
    r"Goa Medical|Pt\.?\s*B\.?D\.?\s*Sharma|PGIMS|Darbhanga Medical|"
    r"Patna Medical|PMCH|SCB Medical|S\.?C\.?B\.?|Gauhati Medical|GMCH|"
    r"Assam Medical|Indira Gandhi Medical|IGMC|Gajra Raja|MGM Medical|"
    r"Moti Lal Nehru|MLN Medical|GSVM|Lala Lajpat Rai|LLRM|Baba Raghav Das|"
    r"BRD Medical|RNT Medical|SN Medical|SP Medical|JLN Medical)\b",
    re.IGNORECASE,
)
_DEEMED_RE = re.compile(r"\b(Deemed|Self[- ]?Financed|Merit Seat)\b", re.IGNORECASE)
_PRIVATE_RE = re.compile(
    r"\b(Private|Trust|Society|Charitable|Mission|Apollo|Fortis|Max\s+Super|"
    r"Max\s+Hospital|Medanta|Aster|Narayana|Manipal|Kasturba Medical|"
    r"Amrita|Symbiosis|D\.?\s*Y\.?\s*Patil|Bharati Vidyapeeth|Datta Meghe|"
    r"Kalinga Institute|KIMS|SUM Hospital|Siksha|SRM\s+Medical|Saveetha|"
    r"Sri Ramachandra|Chettinad|Meenakshi|Sree Balaji|Bhaarath|ACS Medical|"
    r"Vinayaka Mission|Mahatma Gandhi Medical College.*Puducherry|Hamdard|"
    r"Sharda|Santosh|SGT|MM Institute|Maharishi Markandeshwar|Yenepoya|"
    r"JSS Medical|KS Hegde|Father Muller|St\.?\s*John'?s|Christian Medical|"
    r"CMC Vellore|CMC Ludhiana|Sir Ganga Ram|Kokilaben|Hinduja|Breach Candy|"
    r"Jaslok|Lilavati|Nanavati|Wockhardt|Yashoda|Care Hospital|Rainbow|"
    r"Cloudnine|Global Hospital|Gleneagles|KIMS Hospital|Ruby Hall|Deenanath|"
    r"Sahyadri|Columbia Asia|BL Kapur|BLK|Indraprastha Apollo|Batra|Moolchand|"
    r"Artemis|Paras Hospital|Jaypee|Kailash|Metro Hospital|Peerless|Woodlands|"
    r"Belle Vue|Medica|AMRI|CMRI|Desun|BM Birla|Rabindranath Tagore)\b",
    re.IGNORECASE,
)


def clean_college_name(raw: str) -> str:
    """Strip PDF column bleed, leading junk, and trailing PIN/MCC codes."""
    s = re.sub(r"\s+", " ", str(raw or "")).strip()
    if not s:
        return ""
    s = _MCC_CODE_TAIL_RE.sub("", s).strip()
    s = _BLEED_RE.sub("", s).strip()
    s = _PIN_TAIL_RE.sub("", s).strip()
    s = _LEADING_JUNK_RE.sub("", s).strip()
    s = re.sub(r"[,;\-\s]+$", "", s).strip()
    # Fix trailing unclosed parenthesis left by PDF truncation
    if s.count("(") > s.count(")"):
        s = re.sub(r"\s*\([^)]*$", "", s).strip()
    return s or str(raw or "").strip()


def classify_ownership(name: str, quota: str = "", extra_blob: str = "") -> str:
    """Return canonical ownership enum from verified signals only (never guesses)."""
    q = str(quota or "").strip()
    blob = f"{name} {extra_blob}"
    if q in ("Armed Forces",) or _ARMED_RE.search(blob):
        return "Armed Forces"
    if _RAILWAY_RE.search(blob):
        return "Railway"
    if _ESIC_RE.search(blob):
        return "ESIC"
    if q in ("DU", "IP University", "BHU", "AMU") or _CENTRAL_RE.search(blob):
        return "Central / INI"
    if q in ("Deemed", "Deemed (Minority)", "NRI") or _DEEMED_RE.search(q):
        return "Deemed"
    if _PRIVATE_RE.search(blob):
        return "Private"
    if _GOVT_RE.search(blob):
        return "Govt (State)"
    if q == "AIQ":
        return "Govt (State)"
    if q == "DNB":
        return "DNB"
    return "Unknown"


def load_cache() -> dict:
    if CACHE_PATH.exists():
        try:
            return json.loads(CACHE_PATH.read_text(encoding="utf-8"))
        except Exception:
            pass
    return {"aliases": {}}


def save_cache(cache: dict) -> None:
    MASTER_DIR.mkdir(parents=True, exist_ok=True)
    CACHE_PATH.write_text(json.dumps(cache, indent=2, ensure_ascii=False, sort_keys=True), encoding="utf-8")


def _ai_enrich_batch(names: list[str]) -> dict[str, dict]:
    """Optional free-tier Gemini call ONLY for unseen raw strings when GEMINI_API_KEY is set."""
    api_key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not api_key or not names:
        return {}
    prompt = (
        "Normalize these raw Indian medical college names from MCC NEET-PG PDFs. "
        "For each exact input string, return a JSON object mapping the exact input string to "
        '{"clean_name": string, "ownership": one of ["Govt (State)","Central / INI","ESIC","Railway","Armed Forces","Deemed","Private","DNB","Unknown"], "confidence": number 0..1}. '
        "If unsure of ownership, use \"Unknown\" and lower confidence. Return JSON only.\n\n"
        + json.dumps(names, ensure_ascii=False)
    )
    url = f"https://generativelanguage.googleapis.com/v1beta/models/gemini-2.0-flash:generateContent?key={api_key}"
    payload = json.dumps({"contents": [{"parts": [{"text": prompt}]}], "generationConfig": {"responseMimeType": "application/json"}}).encode("utf-8")
    req = urllib.request.Request(url, data=payload, headers={"Content-Type": "application/json"}, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=25) as resp:
            body = json.loads(resp.read().decode("utf-8"))
        txt = body["candidates"][0]["content"]["parts"][0]["text"]
        parsed = json.loads(txt)
        return parsed if isinstance(parsed, dict) else {}
    except Exception:
        return {}


def main() -> int:
    cache = load_cache()
    aliases: dict[str, dict] = cache.setdefault("aliases", {})

    # Optional vacancy signal map by nmc_id / mcc_id
    vac_ownership_hints: dict[str, str] = {}
    if VAC_PATH.exists():
        vac_recs = json.loads(VAC_PATH.read_text(encoding="utf-8")).get("records", [])
        for v in vac_recs:
            mid = str(v.get("mcc_id") or "").strip()
            if mid and mid not in vac_ownership_hints:
                hint = f"{v.get('institute', '')} {v.get('quota', '')}"
                own = classify_ownership(v.get("institute", ""), v.get("quota", ""), hint)
                if own != "Unknown":
                    vac_ownership_hints[mid] = own

    # 1. Enrich closing_ranks.json
    cr_changed = 0
    unseen_for_ai: list[str] = []
    if CR_PATH.exists():
        cr_data = json.loads(CR_PATH.read_text(encoding="utf-8"))
        cr_recs = cr_data.get("records", [])
        for r in cr_recs:
            # Branch canonicalization
            raw_c = str(r.get("course_raw") or r.get("course") or "").strip()
            clean_c = CANONICAL_BRANCH_MAP.get(raw_c, r.get("course", raw_c))
            if clean_c != r.get("course"):
                r.setdefault("course_raw", raw_c)
                r["course"] = clean_c
                cr_changed += 1

            # Institute clean name & ownership
            raw_i = str(r.get("institute_raw") or r.get("institute") or "").strip()
            cached = aliases.get(raw_i)
            clean_i = cached["clean_name"] if (cached and cached.get("confidence", 0) >= 0.85 and cached.get("clean_name")) else clean_college_name(raw_i)
            if clean_i and clean_i != r.get("institute"):
                r.setdefault("institute_raw", raw_i)
                r["institute"] = clean_i
                cr_changed += 1

            mid = str(r.get("nmc_id") or "").strip()
            own = (
                cached["ownership"]
                if (cached and cached.get("confidence", 0) >= 0.85 and cached.get("ownership") not in (None, "", "Unknown"))
                else classify_ownership(raw_i, r.get("quota", ""), vac_ownership_hints.get(mid, ""))
            )
            # If vac hint was specific and rule returned generic DNB/AIQ
            if own in ("DNB", "Unknown") and mid in vac_ownership_hints:
                own = vac_ownership_hints[mid]
            if r.get("ownership") != own:
                r["ownership"] = own
                cr_changed += 1

            if own == "Unknown" and raw_i and raw_i not in aliases and len(unseen_for_ai) < 40:
                unseen_for_ai.append(raw_i)

        # Optional AI pass only on unseen Unknown names when GEMINI_API_KEY is set
        if unseen_for_ai and os.environ.get("GEMINI_API_KEY"):
            ai_res = _ai_enrich_batch(sorted(set(unseen_for_ai)))
            for raw_k, val in ai_res.items():
                if isinstance(val, dict) and val.get("clean_name"):
                    aliases[raw_k] = {
                        "clean_name": str(val["clean_name"]).strip(),
                        "ownership": str(val.get("ownership", "Unknown")).strip(),
                        "confidence": float(val.get("confidence", 0.0) or 0.0),
                    }
            save_cache(cache)

        if cr_changed:
            CR_PATH.write_text(json.dumps(cr_data, separators=(",", ":"), ensure_ascii=False), encoding="utf-8")

        own_counts = Counter(r.get("ownership", "Unknown") for r in cr_recs)
        branch_mapped = sum(1 for r in cr_recs if r.get("course_raw"))
    else:
        cr_recs = []
        own_counts = Counter()
        branch_mapped = 0

    # 2. Enrich colleges_master.json
    master_updated = 0
    review_items = []
    if MASTER_PATH.exists():
        master = json.loads(MASTER_PATH.read_text(encoding="utf-8"))
        for m in master:
            raw_name = str(m.get("raw_name") or m.get("name") or "").strip()
            mid = str(m.get("nmc_id") or "").strip()
            cn = clean_college_name(raw_name)
            own = classify_ownership(raw_name, "", vac_ownership_hints.get(mid, ""))
            if own == "Unknown" and mid in vac_ownership_hints:
                own = vac_ownership_hints[mid]
            if m.get("clean_name") != cn or m.get("ownership") != own:
                m["clean_name"] = cn
                m["ownership"] = own
                master_updated += 1
            if own == "Unknown":
                review_items.append({"nmc_id": mid, "raw_name": raw_name[:180], "clean_name": cn[:120]})
        if master_updated:
            MASTER_PATH.write_text(json.dumps(master, indent=2, ensure_ascii=False), encoding="utf-8")

    # Save audit queue for unresolved names
    QUARANTINE_DIR.mkdir(parents=True, exist_ok=True)
    REVIEW_PATH.write_text(json.dumps({"count": len(review_items), "items": review_items[:200]}, indent=2, ensure_ascii=False), encoding="utf-8")

    print(
        f"ENRICH: cr_changed={cr_changed} | branches_normalized={branch_mapped} | "
        f"master_updated={master_updated} | review_unknown={len(review_items)} | "
        f"ownership={dict(own_counts.most_common())}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
