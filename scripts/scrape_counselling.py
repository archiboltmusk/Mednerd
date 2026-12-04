#!/usr/bin/env python3
"""
Mednerd Automated Official Counselling Notice & PDF Link Scraper
Scrapes public official portals (MCC, WBMCC, NBEMS) for latest PG notices and PDF links.
Outputs data/notices.json for Mednerd's Timeline & Notices feed.
"""
import argparse
import json
import os
import re
from datetime import datetime, timezone
from urllib.parse import urljoin

import requests
from bs4 import BeautifulSoup

HEADERS = {
    "User-Agent": "Mozilla/5.0 (compatible; MednerdBot/1.0; +https://github.com/archiboltmusk/Mednerd)"
}

SOURCES = [
    {
        "name": "MCC PG Counselling",
        "url": "https://mcc.nic.in/pg-medical-counselling/",
        "keywords": ["round", "seat", "matrix", "allotment", "schedule", "notice", "pg", "mop", "stray"]
    },
    {
        "name": "WBMCC (West Bengal)",
        "url": "https://wbmcc.nic.in/",
        "keywords": ["pg", "md", "ms", "dnb", "neet", "counselling", "seat", "notice", "allotment"]
    },
    {
        "name": "NBEMS (DNB / NEET-PG)",
        "url": "https://natboard.edu.in/",
        "keywords": ["neet-pg", "dnb", "counselling", "seat", "notice", "diploma", "result"]
    },
    {
        "name": "Maharashtra (CET Cell)",
        "url": "https://cetcell.mahacet.org/",
        "keywords": ["neet-pg", "md", "ms", "pg medical", "cap", "merit", "allotment", "notice"]
    },
    {
        "name": "Karnataka (KEA PGET)",
        "url": "https://cetonline.karnataka.gov.in/kea/",
        "keywords": ["pget", "neet pg", "pg medical", "allotment", "seat", "mop", "schedule"]
    },
    {
        "name": "Tamil Nadu (TN Health)",
        "url": "https://tnmedicalselection.net/",
        "keywords": ["pg", "md", "ms", "diploma", "dnb", "counselling", "allotment", "rank"]
    }
]


def scrape_portal(source: dict, limit: int = 8):
    items = []
    try:
        resp = requests.get(source["url"], headers=HEADERS, timeout=20)
        resp.raise_for_status()
        soup = BeautifulSoup(resp.text, "html.parser")
        seen = set()
        for a in soup.find_all("a", href=True):
            text = re.sub(r"\s+", " ", a.get_text(" ", strip=True))
            href = a["href"].strip()
            if not text or len(text) < 8 or href.startswith(("#", "javascript:")):
                continue
            full_url = urljoin(source["url"], href)
            low = (text + " " + full_url).lower()
            if any(k in low for k in source["keywords"]) or full_url.lower().endswith(".pdf"):
                if full_url in seen:
                    continue
                seen.add(full_url)
                items.append({
                    "source": source["name"],
                    "title": text[:160],
                    "url": full_url,
                    "isPdf": full_url.lower().endswith(".pdf")
                })
                if len(items) >= limit:
                    break
    except Exception as exc:
        items.append({
            "source": source["name"],
            "title": f"Portal check skipped ({type(exc).__name__}) — click to open official site",
            "url": source["url"],
            "isPdf": False
        })
    return items


def main():
    parser = argparse.ArgumentParser(description="Scrape official NEET-PG counselling notices")
    parser.add_argument("--out", default="data/notices.json", help="Output JSON file path")
    args = parser.parse_args()

    all_notices = []
    for src in SOURCES:
        all_notices.extend(scrape_portal(src))

    payload = {
        "updatedAt": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
        "count": len(all_notices),
        "notices": all_notices
    }

    os.makedirs(os.path.dirname(args.out) or ".", exist_ok=True)
    with open(args.out, "w", encoding="utf-8") as f:
        json.dump(payload, f, indent=2, ensure_ascii=False)
    print(f"Saved {len(all_notices)} notices to {args.out}")


if __name__ == "__main__":
    main()
