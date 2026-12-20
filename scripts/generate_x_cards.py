"""
Auto-generates ready-to-post 1200x675 editorial X/Twitter data cards from
Mednerd's live 2026 closing_ranks.json (and vacancies.json if present).
"""
from __future__ import annotations

import json
import re
import statistics
from collections import defaultdict
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[1]
LIVE_CR = ROOT / "data" / "live" / "2026" / "closing_ranks.json"
LIVE_VAC = ROOT / "data" / "live" / "2026" / "vacancies.json"
OUT_DIR = ROOT / "assets" / "x_cards"

COURSE_MAP = {
    "(NBEMS) GENERAL": "DNB General Medicine",
    "(NBEMS) RADIO": "DNB Radio-Diagnosis",
    "(NBEMS) RESPIRATORY": "DNB Respiratory Medicine",
    "(NBEMS) NUCLEAR": "DNB Nuclear Medicine",
    "(NBEMS) OBSTETRICS": "DNB Obstetrics & Gynaecology",
    "(NBEMS) ORTHOPAEDICS": "DNB Orthopaedics",
    "(NBEMS) PAEDIATRICS": "DNB Paediatrics",
    "(NBEMS) ANAESTHESIOLOGY": "DNB Anaesthesiology",
    "(NBEMS) DERMATOLOGY": "DNB Dermatology",
    "(NBEMS) OPHTHALMOLOGY": "DNB Ophthalmology",
    "(NBEMS) PATHOLOGY": "DNB Pathology",
    "(NBEMS) PSYCHIATRY": "DNB Psychiatry",
    "(NBEMS) EMERGENCY": "DNB Emergency Medicine",
}


def load_font(size: int, bold: bool = False):
    candidates = [
        "/System/Library/Fonts/Supplemental/Arial Bold.ttf" if bold else "/System/Library/Fonts/Supplemental/Arial.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf" if bold else "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/System/Library/Fonts/Helvetica.ttc",
    ]
    for path in candidates:
        if Path(path).exists():
            try:
                return ImageFont.truetype(path, size)
            except Exception:
                pass
    return ImageFont.load_default()


def base_canvas(pill: str, title: str, subtitle: str):
    W, H = 1200, 675
    img = Image.new("RGB", (W, H), (15, 23, 42))
    d = ImageDraw.Draw(img)
    for x in range(0, W, 60):
        d.line([(x, 0), (x, H)], fill=(30, 41, 59), width=1)
    for y in range(0, H, 60):
        d.line([(0, y), (W, y)], fill=(30, 41, 59), width=1)
    d.rectangle([0, 0, 14, H], fill=(79, 70, 229))

    d.rounded_rectangle([64, 42, 64 + max(250, len(pill) * 12 + 40), 80], radius=19, fill=(16, 185, 129))
    d.text((84, 51), pill, font=load_font(17, bold=True), fill=(255, 255, 255))
    d.text((64, 98), title, font=load_font(40, bold=True), fill=(255, 255, 255))
    d.text((64, 148), subtitle, font=load_font(21, bold=False), fill=(148, 163, 184))

    d.text((64, 628), "archiboltmusk.github.io/Mednerd", font=load_font(20, bold=True), fill=(129, 140, 248))
    d.text((840, 628), "Free & Open Source • Zero Paywall", font=load_font(18, bold=False), fill=(100, 116, 139))
    return img, d


def main() -> int:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    if not LIVE_CR.exists():
        print("No closing_ranks.json found; skipping X card generation.")
        return 0

    data = json.loads(LIVE_CR.read_text(encoding="utf-8"))
    raw = data.get("records", [])
    records = []
    for r in raw:
        c = str(r.get("course", "")).strip()
        if re.match(r"^\(NBEMS\)\s*(?:Open|OBC|EWS|SC|ST|UR|GN)\b", c, re.I):
            continue
        c = COURSE_MAP.get(c.upper(), c)
        records.append({**r, "course": c})

    # Card 1: Top Clinical Specialties Snapshot (OPEN, AIQ/DNB)
    by_course = defaultdict(list)
    for r in records:
        if r.get("category") == "OPEN" and r.get("closing_rank"):
            by_course[r["course"]].append(int(r["closing_rank"]))

    top_specs = [
        (c, len(ranks), min(ranks), int(statistics.median(ranks)), max(ranks))
        for c, ranks in by_course.items()
        if len(ranks) >= 15
    ]
    top_specs.sort(key=lambda x: x[3])
    top_specs = top_specs[:8]

    img1, d1 = base_canvas(
        "MCC 2026 ROUND 2 • OPEN",
        "NEET-PG 2026 Specialty Cutoff Ladder",
        f"Median vs Best closing AIR across {len(records):,} verified MCC Round 2 records",
    )
    y = 200
    f_name = load_font(20, bold=True)
    f_meta = load_font(18, bold=False)
    f_num = load_font(20, bold=True)
    max_med = max((s[3] for s in top_specs), default=1)
    for c, cnt, best, med, worst in top_specs:
        d1.rounded_rectangle([64, y, 1136, y + 44], radius=10, fill=(30, 41, 59))
        bar_w = max(24, int(360 * (med / max_med)))
        d1.rounded_rectangle([470, y + 12, 470 + bar_w, y + 32], radius=6, fill=(79, 70, 229))
        d1.text((84, y + 11), c[:34], font=f_name, fill=(248, 250, 252))
        d1.text((860, y + 11), f"Best {best:,}", font=f_meta, fill=(52, 211, 153))
        d1.text((995, y + 11), f"Med {med:,}", font=f_num, fill=(255, 255, 255))
        y += 51
    img1.save(OUT_DIR / "mcc_2026_r2_top_specialties.png", "PNG", optimize=True)

    # Card 2: Top DNB Gems Under AIR 5,000 (OPEN)
    dnb_gems = [
        r for r in records
        if r.get("quota") == "DNB" and r.get("category") == "OPEN" and 1 <= int(r.get("closing_rank", 999999)) <= 5000
    ]
    dnb_gems.sort(key=lambda x: int(x["closing_rank"]))
    seen_inst = set()
    unique_dnb = []
    for r in dnb_gems:
        inst = str(r.get("institute", ""))[:36]
        if inst in seen_inst:
            continue
        seen_inst.add(inst)
        unique_dnb.append(r)
        if len(unique_dnb) >= 6:
            break

    img2, d2 = base_canvas(
        "ZERO-BOND DNB PICK",
        "Top DNB Seats Under AIR 5,000 (2026 R2)",
        "High-stipend, zero-bond alternatives to bonded state MD/MS seats",
    )
    y = 204
    for i, r in enumerate(unique_dnb):
        d2.rounded_rectangle([64, y, 1136, y + 58], radius=12, fill=(30, 41, 59) if i % 2 == 0 else (23, 32, 51))
        d2.text((88, y + 10), str(r.get("institute", ""))[:52], font=load_font(20, bold=True), fill=(248, 250, 252))
        d2.text((88, y + 34), f"{r.get('course', '')[:42]}  •  OPEN  •  {r.get('round', 'R2')}", font=load_font(16), fill=(148, 163, 184))
        d2.text((945, y + 17), f"AIR {int(r['closing_rank']):,}", font=load_font(24, bold=True), fill=(52, 211, 153))
        y += 66
    img2.save(OUT_DIR / "hidden_dnb_gems.png", "PNG", optimize=True)

    print("X_CARDS_GENERATED:", sorted(p.name for p in OUT_DIR.glob("*.png")))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
