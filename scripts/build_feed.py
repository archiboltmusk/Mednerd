"""Generate a zero-cost RSS 2.0 feed (`data/live/2026/feed.xml`) on every CI run."""
from __future__ import annotations

import json
import os
import re
from datetime import datetime, timezone
from email.utils import format_datetime
from pathlib import Path
from xml.sax.saxutils import escape

ROOT = Path(__file__).resolve().parents[1]
LIVE_DIR = ROOT / "data" / "live" / "2026"
META_PATH = LIVE_DIR / "meta.json"
FEED_PATH = LIVE_DIR / "feed.xml"


def _detect_site_url() -> str:
    env_url = os.environ.get("MEDNERD_SITE_URL", "").strip()
    if env_url:
        return env_url.rstrip("/") + "/"
    idx = ROOT / "index.html"
    if idx.exists():
        m = re.search(r'<meta[^>]+property="og:url"[^>]+content="([^"]+)"', idx.read_text(encoding="utf-8"))
        if m:
            return m.group(1).rstrip("/") + "/"
    return "./"


def main() -> int:
    meta = json.loads(META_PATH.read_text(encoding="utf-8")) if META_PATH.exists() else {}
    now = datetime.now(timezone.utc)
    updated_raw = meta.get("updated_utc") or now.isoformat()
    try:
        pub_dt = datetime.fromisoformat(updated_raw.replace("Z", "+00:00"))
    except Exception:
        pub_dt = now

    site_url = _detect_site_url()
    cr_count = int(meta.get("closing_ranks_count", 0))
    tagged = int(meta.get("state_tagged_count", 0))
    vac26 = int(meta.get("vacancies_2026_rows", 0))
    clear26 = int(meta.get("clear_2026_seats", 0))
    q_count = int(meta.get("quarantined_files", 0))
    guid = f"mednerd-{pub_dt.strftime('%Y%m%d')}-{cr_count}-{vac26}"

    title = f"Mednerd Live Sync: {cr_count:,} closing ranks • {clear26:,} Clear 2026 seats"
    desc = (
        f"Verified NEET-PG 2026 data updated ({pub_dt.strftime('%Y-%m-%d %H:%M UTC')}): "
        f"{cr_count:,} MCC closing ranks ({tagged:,} state-tagged), "
        f"{vac26:,} 2026 vacancy rows ({clear26:,} Clear seats), "
        f"{q_count} quarantined PDFs awaiting layout review."
    )

    xml = f"""<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0">
  <channel>
    <title>Mednerd — Live NEET-PG 2026 Counselling Alerts</title>
    <link>{escape(site_url)}</link>
    <description>Free, open-source MCC &amp; State NEET-PG closing rank, seat matrix, and vacancy updates.</description>
    <lastBuildDate>{format_datetime(pub_dt)}</lastBuildDate>
    <item>
      <title>{escape(title)}</title>
      <link>{escape(site_url)}#chances</link>
      <guid isPermaLink="false">{escape(guid)}</guid>
      <pubDate>{format_datetime(pub_dt)}</pubDate>
      <description>{escape(desc)}</description>
    </item>
  </channel>
</rss>
"""
    FEED_PATH.write_text(xml, encoding="utf-8")
    print(f"BUILT: feed.xml ({FEED_PATH.stat().st_size:,} B) | site={site_url} | guid={guid}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
