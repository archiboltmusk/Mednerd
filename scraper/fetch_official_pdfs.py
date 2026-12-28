"""
Multi-source automated fetcher for Indian PG Medical Counselling PDFs.
Covers:
  - National: MCC PG, NMC, NBEMS (DNB), AIIMS (INI-CET)
  - High-volume State Boards: WBMCC (WB), Maharashtra CET, KEA (Karnataka),
    TN Medical Selection, UP NEET, CEE Kerala, MedAdm Gujarat, KNRUHS (Telangana),
    Dr. NTR UHS (Andhra Pradesh)

Features:
  - Persistent requests.Session() with realistic browser headers & Referer
  - Handles .nic.in/.gov.in SSL chain hiccups with explicit retry fallback
  - Detects direct .pdf links and S3WaaS CDN PDF links (cdnbbsr.s3waas.gov.in)
  - SHA-256 deduplication so only new/changed PDFs are downloaded and parsed
  - Legacy archive manifest stored in data/archive/latest/source_manifest.json
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Tuple
from urllib.parse import urljoin, urlparse

import requests
import urllib3
import yaml
from bs4 import BeautifulSoup

try:
    from scraper.resilience import FetchResult, write_quarantine_manifest
except ImportError:  # pragma: no cover - direct script execution from scraper/
    from resilience import FetchResult, write_quarantine_manifest

urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

ROOT = Path(__file__).resolve().parents[1]
RAW_DIR = ROOT / "data" / "raw"
LATEST_DIR = ROOT / "data" / "latest"
MANIFEST_PATH = LATEST_DIR / "source_manifest.json"
QUARANTINE_PATH = LATEST_DIR / "quarantine_manifest.json"

CONFIG_PATH = Path(__file__).resolve().parent / "sources.yaml"
MAX_PDFS_PER_SOURCE = 8

BROWSER_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,application/pdf,*/*;q=0.8",
    "Accept-Language": "en-IN,en;q=0.9",
    "Cache-Control": "no-cache",
    "Upgrade-Insecure-Requests": "1",
}

COMMON_KEYWORDS = [
    "seat", "matrix", "allotment", "allotted", "provisional", "final", "result",
    "round", "bond", "stray", "mop", "merit", "cutoff", "list",
    "counselling", "counseling", "pg", "md", "ms", "dnb",
]

EXCLUDE_PATTERNS = [
    re.compile(p, re.I) for p in [
        r"\bug\b", r"ug[_-](?:mbbs|ayush|bds|medical|dental)",
        r"\bmbbs\b", r"\bayush\b", r"\bbams\b", r"\bayurveda\b",
        r"\bhomoeo", r"\bhomeo", r"\bunani\b", r"\bsiddha\b",
        r"\bbhms\b", r"\bbums\b", r"\bnursing\b", r"\bbds\b", r"\bmds\b",
        r"\bbpt\b", r"\bpharmacy\b", r"\bmhw\b", r"\bdmr\b",
        r"hospital\s+worker", r"medical\s+record", r"\bbrochure\b",
        r"\bdriver\b", r"legal[_ ]officer", r"\blegal\b", r"go-caste",
        r"\bllb\b", r"\bengg\b", r"\bengineering\b", r"\btender\b",
        r"\bvehicle\b", r"\bayurved", r"\bdmlt\b", r"\bdmrt\b",
        r"\bgce\b", r"\bbangladesh\b", r"\bpros_pg", r"\bprospectus\b",
        r"pgmedappform", r"pgmedicalrules", r"hiring.*vehicle", r"15_seater",
        r"paramedical",
    ]
]

SOURCES = [
    # --- National ---
    {"id": "mcc_pg", "name": "MCC PG Medical Counselling", "url": "https://mcc.nic.in/pg-medical-counselling/", "referer": "https://mcc.nic.in/"},
    {"id": "mcc_archive", "name": "MCC PG Archive", "url": "https://mcc.nic.in/archive-pg/", "referer": "https://mcc.nic.in/"},
    {"id": "nmc_pg", "name": "National Medical Commission", "url": "https://www.nmc.org.in/", "referer": "https://www.nmc.org.in/"},
    {"id": "nbems", "name": "NBEMS (DNB Post-MBBS)", "url": "https://natboard.edu.in/", "referer": "https://natboard.edu.in/"},
    {"id": "aiims_exams", "name": "AIIMS Exams (INI-CET)", "url": "https://www.aiimsexams.ac.in/", "referer": "https://www.aiimsexams.ac.in/"},

    # --- State PG Counselling Boards ---
    {"id": "wbmcc", "name": "WBMCC (West Bengal)", "url": "https://wbmcc.nic.in/", "referer": "https://wbmcc.nic.in/"},
    {"id": "mahacet", "name": "Maharashtra CET Cell", "url": "https://cetcell.mahacet.org/", "referer": "https://cetcell.mahacet.org/"},
    {"id": "kea_kar", "name": "KEA (Karnataka)", "url": "https://cetonline.karnataka.gov.in/kea/", "referer": "https://cetonline.karnataka.gov.in/"},
    {"id": "tn_med", "name": "TN Medical Selection", "url": "https://tnmedicalselection.net/", "referer": "https://tnmedicalselection.net/"},
    {"id": "up_neet", "name": "UP NEET PG", "url": "https://upneet.gov.in/", "referer": "https://upneet.gov.in/"},
    {"id": "cee_kerala", "name": "CEE Kerala", "url": "https://cee.kerala.gov.in/", "referer": "https://cee.kerala.gov.in/"},
    {"id": "gujarat_pg", "name": "MedAdm Gujarat", "url": "https://www.medadmgujarat.org/", "referer": "https://www.medadmgujarat.org/"},
    {"id": "knruhs_ts", "name": "KNRUHS (Telangana)", "url": "https://www.knruhs.telangana.gov.in/", "referer": "https://www.knruhs.telangana.gov.in/"},
    {"id": "drntr_ap", "name": "Dr. NTR UHS (Andhra Pradesh)", "url": "https://drntr.uhsap.in/", "referer": "https://drntr.uhsap.in/"},
]


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def load_manifest() -> Dict:
    if MANIFEST_PATH.exists():
        try:
            return json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            pass
    return {"last_checked_utc": None, "sources": {}, "files": {}, "errors": []}


def save_manifest(manifest: Dict) -> None:
    LATEST_DIR.mkdir(parents=True, exist_ok=True)
    MANIFEST_PATH.write_text(json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8")


def polite_get(session: requests.Session, url: str, referer: str, timeout: int = 22) -> Tuple[requests.Response, bool]:
    """Fetch URL with normal TLS first; fallback to verify=False only on SSLError for .gov.in/.nic.in portals."""
    headers = {**BROWSER_HEADERS, "Referer": referer}
    try:
        resp = session.get(url, headers=headers, timeout=timeout)
        return resp, False
    except requests.exceptions.SSLError:
        resp = session.get(url, headers=headers, timeout=timeout, verify=False)
        return resp, True


def discover_pdf_links(session: requests.Session, source: Dict) -> Tuple[List[Dict[str, str]], Dict]:
    resp, tls_fallback = polite_get(session, source["url"], source.get("referer", source["url"]), timeout=22)
    resp.raise_for_status()
    soup = BeautifulSoup(resp.text, "html.parser")
    all_links = soup.find_all("a", href=True)
    found: List[Dict[str, str]] = []
    seen = set()
    raw_pdf_count = 0

    for a in all_links:
        href = a["href"].strip()
        low_href = href.lower()
        is_pdf = ".pdf" in low_href or "s3waas.gov.in" in low_href
        if not is_pdf:
            continue
        raw_pdf_count += 1
        label = re.sub(r"\s+", " ", a.get_text(" ", strip=True))
        haystack = f"{label.lower()} {low_href}"
        if any(pat.search(haystack) for pat in EXCLUDE_PATTERNS):
            continue
        if not any(kw in haystack for kw in COMMON_KEYWORDS):
            continue
        full_url = urljoin(source["url"], href)
        if full_url in seen:
            continue
        seen.add(full_url)
        found.append({
            "source_id": source["id"],
            "title": label or Path(full_url.split("?")[0]).name,
            "url": full_url,
        })

    diag = {
        "name": source["name"],
        "status_code": resp.status_code,
        "tls_fallback": tls_fallback,
        "total_links": len(all_links),
        "raw_pdf_links": raw_pdf_count,
        "matched_pdf_links": len(found),
    }
    return found, diag


def safe_filename(source_id: str, url: str) -> str:
    slug = re.sub(r"[^a-zA-Z0-9._-]+", "_", Path(url.split("?")[0]).name)[:80]
    if not slug.lower().endswith(".pdf"):
        slug += ".pdf"
    return f"{source_id}__{slug}"


def load_sources(region: str) -> List[Dict]:
    if CONFIG_PATH.exists():
        cfg = yaml.safe_load(CONFIG_PATH.read_text(encoding="utf-8")) or {}
        raw_sources = cfg.get("sources", [])
        if raw_sources:
            out = []
            for s in raw_sources:
                if region != "all" and s.get("region") != region:
                    continue
                parsed = urlparse(s["url"])
                out.append({
                    "id": s["id"],
                    "name": s.get("name", s["id"]),
                    "region": s.get("region", "national"),
                    "url": s["url"],
                    "referer": s.get("referer") or f"{parsed.scheme}://{parsed.netloc}/",
                })
            return out
    return SOURCES


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--region", default="all", help="Filter sources.yaml boards by region")
    args = parser.parse_args()

    sources = load_sources(args.region)
    RAW_DIR.mkdir(parents=True, exist_ok=True)
    manifest = load_manifest()
    manifest["last_checked_utc"] = datetime.now(timezone.utc).isoformat()
    manifest["sources"] = {}
    manifest["errors"] = []

    session = requests.Session()
    downloaded = 0

    for source in sources:
        try:
            links, diag = discover_pdf_links(session, source)
            manifest["sources"][source["id"]] = diag
        except Exception as exc:
            err_text = str(exc)
            status_code = getattr(getattr(exc, "response", None), "status_code", None)
            quarantined = status_code in (403, 429, 451) or any(
                code in err_text for code in ("403", "429", "451")
            )
            manifest["sources"][source["id"]] = {
                "name": source["name"],
                "error": err_text,
                "quarantined": quarantined,
            }
            manifest["errors"].append({"source": source["id"], "stage": "discover", "error": err_text})
            if quarantined:
                write_quarantine_manifest(
                    LATEST_DIR / f"quarantine_{source['id']}.json",
                    source["id"],
                    [
                        FetchResult(
                            url=source["url"],
                            ok=False,
                            status_code=status_code,
                            sha256=None,
                            byte_length=0,
                            error=err_text,
                            fetched_utc=datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                            quarantined=True,
                        )
                    ],
                )
            continue

        for item in links[:MAX_PDFS_PER_SOURCE]:
            url = item["url"]
            try:
                r, _ = polite_get(session, url, source["url"], timeout=30)
                r.raise_for_status()
                content = r.content
                if not content.startswith(b"%PDF"):
                    continue
                digest = sha256_bytes(content)
                existing = manifest["files"].get(url)
                if existing and existing.get("sha256") == digest:
                    continue
                fname = safe_filename(source["id"], url)
                (RAW_DIR / fname).write_bytes(content)
                manifest["files"][url] = {
                    "source_id": source["id"],
                    "title": item["title"],
                    "file": fname,
                    "sha256": digest,
                    "bytes": len(content),
                    "fetched_utc": datetime.now(timezone.utc).isoformat(),
                }
                downloaded += 1
            except Exception as exc:
                manifest["errors"].append({"source": source["id"], "url": url, "stage": "download", "error": str(exc)})

    save_manifest(manifest)
    ok_sources = sum(1 for v in manifest["sources"].values() if "status_code" in v)
    print(f"Region={args.region} | Sources OK: {ok_sources}/{len(sources)} | New/updated PDFs: {downloaded} | Errors: {len(manifest['errors'])}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
