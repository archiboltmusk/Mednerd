"""
Zero-cost automated fetcher for official NEET-PG / MCC / NMC / WBMCC PDFs.
- Uses a persistent requests Session with realistic browser headers to avoid .nic.in 403s
- Also checks MCC's S3WaaS CDN PDF host (cdnbbsr.s3waas.gov.in) links
- Logs per-source discovery diagnostics into source_manifest.json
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

SOURCES = [
    {
        "id": "mcc_pg",
        "name": "MCC PG Medical Counselling",
        "url": "https://mcc.nic.in/pg-medical-counselling/",
        "referer": "https://mcc.nic.in/",
        "keywords": ["seat", "matrix", "allotment", "provisional", "final", "result", "round", "bond", "schedule", "stray", "mop"],
    },
    {
        "id": "nmc_pg",
        "name": "National Medical Commission",
        "url": "https://www.nmc.org.in/",
        "referer": "https://www.nmc.org.in/",
        "keywords": ["seat", "matrix", "postgraduate", "pg", "md", "ms", "notice", "pdf"],
    },
    {
        "id": "wbmcc",
        "name": "WBMCC (West Bengal PG)",
        "url": "https://wbmcc.nic.in/",
        "referer": "https://wbmcc.nic.in/",
        "keywords": ["seat", "matrix", "allotment", "round", "pg", "notice", "schedule", "list"],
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
    return {"last_checked_utc": None, "sources": {}, "files": {}, "errors": []}


def save_manifest(manifest: Dict) -> None:
    LATEST_DIR.mkdir(parents=True, exist_ok=True)
    MANIFEST_PATH.write_text(json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8")


def discover_pdf_links(session: requests.Session, source: Dict) -> tuple[List[Dict[str, str]], Dict]:
    headers = {**BROWSER_HEADERS, "Referer": source.get("referer", source["url"])}
    resp = session.get(source["url"], headers=headers, timeout=30)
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
        if not any(kw in haystack for kw in source["keywords"]):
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
        "status_code": resp.status_code,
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


def main() -> int:
    RAW_DIR.mkdir(parents=True, exist_ok=True)
    manifest = load_manifest()
    manifest["last_checked_utc"] = datetime.now(timezone.utc).isoformat()
    manifest["sources"] = {}
    manifest["errors"] = []

    session = requests.Session()
    downloaded = 0

    for source in SOURCES:
        try:
            links, diag = discover_pdf_links(session, source)
            manifest["sources"][source["id"]] = diag
        except Exception as exc:
            manifest["sources"][source["id"]] = {"error": str(exc)}
            manifest["errors"].append({"source": source["id"], "stage": "discover", "error": str(exc)})
            continue

        for item in links[:15]:
            url = item["url"]
            try:
                r = session.get(
                    url,
                    headers={**BROWSER_HEADERS, "Referer": source["url"]},
                    timeout=35,
                )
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
    print(f"Done. New/updated PDFs: {downloaded} | Sources: {json.dumps(manifest['sources'])} | Errors: {len(manifest['errors'])}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
