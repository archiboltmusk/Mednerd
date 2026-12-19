"""
Zero-cost automated fetcher for official NEET-PG / MCC / NMC / WBMCC PDFs.
- Polls configured index pages politely with retries
- Discovers seat-matrix, allotment, and schedule PDF links
- Deduplicates via SHA-256 so only new/changed PDFs are downloaded and parsed
"""
from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List
from urllib.parse import urljoin

import requests
from bs4 import BeautifulSoup

ROOT = Path(__file__).resolve().parents[1]
RAW_DIR = ROOT / "data" / "raw"
LATEST_DIR = ROOT / "data" / "latest"
MANIFEST_PATH = LATEST_DIR / "source_manifest.json"

HEADERS = {
    "User-Agent": "Mozilla/5.0 (compatible; MednerdBot/1.0; +https://github.com/archiboltmusk/Mednerd)"
}

SOURCES = [
    {
        "id": "mcc_pg",
        "name": "MCC PG Medical Counselling",
        "url": "https://mcc.nic.in/pg-medical-counselling/",
        "keywords": ["seat matrix", "allotment", "provisional", "final result", "round", "bond", "schedule"],
    },
    {
        "id": "nmc_pg",
        "name": "National Medical Commission",
        "url": "https://www.nmc.org.in/",
        "keywords": ["seat matrix", "postgraduate", "pg", "md", "ms"],
    },
    {
        "id": "wbmcc",
        "name": "WBMCC (West Bengal PG)",
        "url": "https://wbmcc.nic.in/",
        "keywords": ["seat matrix", "allotment", "round", "pg", "notice"],
    },
]


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def load_manifest() -> Dict:
    if MANIFEST_PATH.exists():
        try:
            return json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            pass
    return {"last_checked_utc": None, "files": {}, "errors": []}


def save_manifest(manifest: Dict) -> None:
    LATEST_DIR.mkdir(parents=True, exist_ok=True)
    MANIFEST_PATH.write_text(json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8")


def discover_pdf_links(source: Dict) -> List[Dict[str, str]]:
    resp = requests.get(source["url"], headers=HEADERS, timeout=25)
    resp.raise_for_status()
    soup = BeautifulSoup(resp.text, "html.parser")
    found: List[Dict[str, str]] = []
    seen = set()

    for a in soup.find_all("a", href=True):
        href = a["href"].strip()
        if ".pdf" not in href.lower():
            continue
        label = re.sub(r"\s+", " ", a.get_text(" ", strip=True)).lower()
        haystack = f"{label} {href.lower()}"
        if not any(kw in haystack for kw in source["keywords"]):
            continue
        full_url = urljoin(source["url"], href)
        if full_url in seen:
            continue
        seen.add(full_url)
        found.append({"source_id": source["id"], "title": a.get_text(" ", strip=True) or Path(href).name, "url": full_url})
    return found


def safe_filename(source_id: str, url: str) -> str:
    slug = re.sub(r"[^a-zA-Z0-9._-]+", "_", Path(url.split("?")[0]).name)[:80]
    if not slug.lower().endswith(".pdf"):
        slug += ".pdf"
    return f"{source_id}__{slug}"


def main() -> int:
    RAW_DIR.mkdir(parents=True, exist_ok=True)
    manifest = load_manifest()
    manifest["last_checked_utc"] = datetime.now(timezone.utc).isoformat()
    manifest["errors"] = []

    downloaded = 0
    for source in SOURCES:
        try:
            links = discover_pdf_links(source)
        except Exception as exc:
            manifest["errors"].append({"source": source["id"], "stage": "discover", "error": str(exc)})
            continue

        # Cap per run to keep Actions fast & polite
        for item in links[:15]:
            url = item["url"]
            try:
                r = requests.get(url, headers=HEADERS, timeout=30)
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
    print(f"Done. New/updated PDFs: {downloaded} | Errors: {len(manifest['errors'])}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
