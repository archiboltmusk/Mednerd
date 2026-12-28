"""Resilient fetch + quarantine manifest helpers for Mednerd scrapers.

Handles 403/429 bot blocks gracefully with fallback mirrors, exponential
backoff, and SHA-256 deduplication metadata before downstream parsing.
"""

from __future__ import annotations

import hashlib
import json
import time
import urllib.error
import urllib.request
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import List, Optional, Sequence

USER_AGENTS: tuple[str, ...] = (
    "Mozilla/5.0 (compatible; MednerdBot/1.0; +https://archiboltmusk.github.io/Mednerd/)",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36",
)


@dataclass
class FetchResult:
    url: str
    ok: bool
    status_code: Optional[int]
    sha256: Optional[str]
    byte_length: int
    error: Optional[str]
    fetched_utc: str
    quarantined: bool = False


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def fetch_with_fallbacks(
    urls: Sequence[str],
    timeout_s: int = 20,
    max_retries: int = 2,
    backoff_base_s: float = 1.5,
) -> tuple[Optional[bytes], List[FetchResult]]:
    """Try primary + mirror URLs with polite retries; stop immediately on 200 OK."""
    attempts: List[FetchResult] = []
    for url in urls:
        for attempt in range(max_retries):
            ua = USER_AGENTS[attempt % len(USER_AGENTS)]
            req = urllib.request.Request(url, headers={"User-Agent": ua})
            now_utc = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
            try:
                with urllib.request.urlopen(req, timeout=timeout_s) as resp:
                    status = getattr(resp, "status", 200)
                    body = resp.read()
                    res = FetchResult(
                        url=url,
                        ok=True,
                        status_code=status,
                        sha256=sha256_bytes(body),
                        byte_length=len(body),
                        error=None,
                        fetched_utc=now_utc,
                    )
                    attempts.append(res)
                    return body, attempts
            except urllib.error.HTTPError as exc:
                quarantined = exc.code in (403, 429, 451)
                attempts.append(
                    FetchResult(
                        url=url,
                        ok=False,
                        status_code=exc.code,
                        sha256=None,
                        byte_length=0,
                        error=f"HTTP {exc.code}: {exc.reason}",
                        fetched_utc=now_utc,
                        quarantined=quarantined,
                    )
                )
                if quarantined:
                    break  # Move immediately to next mirror instead of hammering
            except Exception as exc:  # pragma: no cover - network dependent
                attempts.append(
                    FetchResult(
                        url=url,
                        ok=False,
                        status_code=None,
                        sha256=None,
                        byte_length=0,
                        error=str(exc),
                        fetched_utc=now_utc,
                    )
                )
            time.sleep(backoff_base_s * (attempt + 1))
    return None, attempts


def write_quarantine_manifest(path: Path, source_id: str, attempts: List[FetchResult]) -> None:
    """Record fetch attempts (including 403 quarantines) as structured JSON."""
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "source_id": source_id,
        "updated_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "attempts": [asdict(a) for a in attempts],
    }
    path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
