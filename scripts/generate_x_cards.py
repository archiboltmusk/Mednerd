"""
Auto-generates 1080x1350 (4:5 portrait) Economist / FT-style editorial X & Instagram
data cards from Mednerd's live 2026 verified JSON files on every CI run.

Cards generated in assets/x_cards/:
  1. mcc_2026_r2_top_specialties.png  — Specialty Cutoff Ladder (UR/OPEN, Best vs Median AIR)
  2. seat_increase_2026.png           — YoY Clear Vacancy Seat Increase (2026 vs 2025 by MCC code)
  3. bond_vs_stipend_2026.png         — State PG Monthly Stipend vs Service Bond Years
"""
from __future__ import annotations

import json
import statistics
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[1]
LIVE_CR = ROOT / "data" / "live" / "2026" / "closing_ranks.json"
SEAT_INC = ROOT / "data" / "live" / "2026" / "seat_increase.json"
BOND_REF = ROOT / "data" / "master" / "state_bond_stipend.json"
OUT_DIR = ROOT / "assets" / "x_cards"

W, H = 1080, 1350
PAD = 72

NEWSPRINT = (250, 249, 246)
INK = (15, 23, 42)
MUTED = (100, 116, 139)
RULE = (226, 232, 240)
ACCENT_INDIGO = (79, 70, 229)
ACCENT_EMERALD = (5, 150, 105)
ACCENT_ROSE = (225, 29, 72)

NAVY = (15, 23, 42)
NAVY_CARD = (30, 41, 59)
NAVY_RULE = (51, 65, 85)
WHITE = (248, 250, 252)
SLATE_LIGHT = (148, 163, 184)

CODE_LABELS = {
    "ANAT": "Anatomy",
    "ORTH": "Orthopaedics",
    "ASTH": "Anaesthesiology",
    "GMED": "General Medicine",
    "PATH": "Pathology",
    "PAED": "Paediatrics",
    "PHYS": "Physiology",
    "RADD": "Radio-Diagnosis",
    "OBGY": "Obst. & Gynae",
    "GSUR": "General Surgery",
    "BIOC": "Biochemistry",
    "MICR": "Microbiology",
    "PHAR": "Pharmacology",
    "OPHT": "Ophthalmology",
    "PSYC": "Psychiatry",
    "DERM": "Dermatology",
}


def load_font(size: int, bold: bool = False, serif: bool = False):
    if serif:
        cands = [
            "/System/Library/Fonts/Supplemental/Georgia Bold.ttf" if bold else "/System/Library/Fonts/Supplemental/Georgia.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSerif-Bold.ttf" if bold else "/usr/share/fonts/truetype/dejavu/DejaVuSerif.ttf",
        ]
    else:
        cands = [
            "/System/Library/Fonts/Supplemental/Arial Bold.ttf" if bold else "/System/Library/Fonts/Supplemental/Arial.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf" if bold else "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
            "/System/Library/Fonts/Helvetica.ttc",
        ]
    for p in cands:
        if Path(p).exists():
            try:
                return ImageFont.truetype(p, size)
            except Exception:
                pass
    return ImageFont.load_default()


def draw_header(d: ImageDraw.ImageDraw, eyebrow: str, title: str, subtitle: str, dark: bool = False):
    fg = WHITE if dark else INK
    sub = SLATE_LIGHT if dark else MUTED
    accent = (129, 140, 248) if dark else ACCENT_INDIGO
    rule_col = NAVY_RULE if dark else RULE

    # Top accent bar
    d.rectangle([0, 0, W, 12], fill=ACCENT_EMERALD if dark else ACCENT_INDIGO)
    d.text((PAD, 68), eyebrow.upper(), font=load_font(20, bold=True), fill=accent)
    d.text((PAD, 108), title, font=load_font(54, bold=True, serif=True), fill=fg)
    d.text((PAD, 184), subtitle, font=load_font(24), fill=sub)
    d.line([(PAD, 236), (W - PAD, 236)], fill=rule_col, width=2)


def draw_footer(d: ImageDraw.ImageDraw, source_note: str, dark: bool = False):
    rule_col = NAVY_RULE if dark else RULE
    fg = WHITE if dark else INK
    sub = SLATE_LIGHT if dark else MUTED
    d.line([(PAD, H - 108), (W - PAD, H - 108)], fill=rule_col, width=2)
    d.text((PAD, H - 82), "MEDNERD · FREE & OPEN DATA", font=load_font(21, bold=True), fill=fg)
    date_str = datetime.now(timezone.utc).strftime("%d %b %Y")
    d.text((PAD, H - 50), f"{source_note} · Updated {date_str}", font=load_font(18), fill=sub)
    d.text((W - PAD - 245, H - 72), "Zero Paywall • Free", font=load_font(22, bold=True), fill=ACCENT_EMERALD)


def make_specialties_card() -> None:
    if not LIVE_CR.exists():
        return
    data = json.loads(LIVE_CR.read_text(encoding="utf-8"))
    recs = data.get("records", [])
    by_course = defaultdict(list)
    for r in recs:
        cat = str(r.get("category", "")).upper()
        if cat in ("UR/OPEN", "OPEN", "UR") and r.get("closing_rank"):
            c = str(r.get("course", "")).strip()
            if c and not c.startswith("(") and "Seat" not in c:
                by_course[c].append(int(r["closing_rank"]))

    rows = [
        (c, len(rk), min(rk), int(statistics.median(rk)))
        for c, rk in by_course.items()
        if len(rk) >= 20
    ]
    rows.sort(key=lambda x: x[3])
    rows = rows[:10]

    img = Image.new("RGB", (W, H), NEWSPRINT)
    d = ImageDraw.Draw(img)
    draw_header(
        d,
        "NEET-PG 2026 · MCC Verified Data",
        "Specialty Cutoff Ladder",
        f"UR/OPEN median vs best closing AIR ({len(recs):,} records)",
        dark=False,
    )

    y = 278
    max_med = max((r[3] for r in rows), default=1)
    bar_x = 460
    bar_max_w = 340
    for c, cnt, best, med in rows:
        d.text((PAD, y + 6), c.replace("Obstetrics & Gynaecology", "Obst. & Gynae")[:28], font=load_font(24, bold=True), fill=INK)
        d.text((PAD, y + 36), f"n={cnt} · Best {best:,}", font=load_font(18), fill=MUTED)
        # Background track
        d.rounded_rectangle([bar_x, y + 20, bar_x + bar_max_w, y + 40], radius=10, fill=RULE)
        bw = max(18, int(bar_max_w * (med / max_med)))
        d.rounded_rectangle([bar_x, y + 20, bar_x + bw, y + 40], radius=10, fill=ACCENT_INDIGO)
        d.text((bar_x + bar_max_w + 22, y + 12), f"{med:,}", font=load_font(28, bold=True), fill=INK)
        d.line([(PAD, y + 76), (W - PAD, y + 76)], fill=RULE, width=1)
        y += 92

    draw_footer(d, "Source: MCC 2026 R1/R2 Allotment PDFs", dark=False)
    img.save(OUT_DIR / "mcc_2026_r2_top_specialties.png", "PNG", optimize=True)


def make_seat_increase_card() -> None:
    if not SEAT_INC.exists():
        return
    data = json.loads(SEAT_INC.read_text(encoding="utf-8"))
    top = data.get("top_increases", [])[:8]
    net = int(data.get("net_delta", 0))
    s25 = int(data.get("total_2025_clear_seats", 0))
    s26 = int(data.get("total_2026_clear_seats", 0))

    img = Image.new("RGB", (W, H), NEWSPRINT)
    d = ImageDraw.Draw(img)
    draw_header(
        d,
        "Year-over-Year Seat Matrix Diff",
        f"2026 Clear Seats: {net:+d} Net",
        f"Matched by MCC branch code · {s25:,} (2025) → {s26:,} (2026)",
        dark=False,
    )

    y = 286
    max_delta = max((int(x["delta"]) for x in top), default=1)
    for item in top:
        code = item["code"]
        label = CODE_LABELS.get(code, code)
        delta = int(item["delta"])
        d.text((PAD, y + 8), f"{label}", font=load_font(27, bold=True), fill=INK)
        d.text((PAD, y + 42), f"{code} · {item['seats_2025']:,} → {item['seats_2026']:,}", font=load_font(19), fill=MUTED)
        bar_x = 460
        bar_max_w = 340
        d.rounded_rectangle([bar_x, y + 26, bar_x + bar_max_w, y + 50], radius=12, fill=RULE)
        bw = max(20, int(bar_max_w * (delta / max_delta)))
        d.rounded_rectangle([bar_x, y + 26, bar_x + bw, y + 50], radius=12, fill=ACCENT_EMERALD)
        d.text((bar_x + bar_max_w + 26, y + 18), f"+{delta:,}", font=load_font(32, bold=True), fill=ACCENT_EMERALD)
        d.line([(PAD, y + 88), (W - PAD, y + 88)], fill=RULE, width=1)
        y += 108

    draw_footer(d, "Source: MCC 2025 vs 2026 Clear Vacancy PDFs", dark=False)
    img.save(OUT_DIR / "seat_increase_2026.png", "PNG", optimize=True)


def make_bond_stipend_card() -> None:
    if not BOND_REF.exists():
        return
    states = json.loads(BOND_REF.read_text(encoding="utf-8")).get("states", {})
    rows = [
        (st, int(v["stipend_monthly"]), v.get("bond_years"), v.get("penalty", ""))
        for st, v in states.items()
        if v.get("stipend_monthly")
    ]
    rows.sort(key=lambda x: -x[1])
    # Top 8 + West Bengal if outside top 8
    chosen = rows[:8]
    if all(r[0] != "West Bengal" for r in chosen):
        wb = [r for r in rows if r[0] == "West Bengal"]
        if wb:
            chosen = chosen[:7] + wb

    img = Image.new("RGB", (W, H), NAVY)
    d = ImageDraw.Draw(img)
    draw_header(
        d,
        "State PG Bond & Stipend Guide",
        "Monthly Stipend vs Bond",
        "Government MD/MS reference median (verify in state brochure)",
        dark=True,
    )

    y = 286
    max_s = max((r[1] for r in chosen), default=1)
    for st, stip, byr, pen in chosen:
        sub_txt = (f"{byr} yr bond · {pen.replace(chr(8377), 'Rs. ')}" if byr is not None else "Verify bond terms in state brochure")
        d.text((PAD, y + 8), st[:22], font=load_font(27, bold=True), fill=WHITE)
        d.text((PAD, y + 42), sub_txt.replace('unserved (Dip 2 yr)', 'unserved')[:42], font=load_font(18), fill=SLATE_LIGHT)
        bar_x = 460
        bar_max_w = 340
        d.rounded_rectangle([bar_x, y + 26, bar_x + bar_max_w, y + 50], radius=12, fill=NAVY_CARD)
        bw = max(24, int(bar_max_w * (stip / max_s)))
        col = ACCENT_EMERALD if (byr is not None and byr <= 1) else ACCENT_ROSE if (byr is not None and byr >= 3) else (129, 140, 248)
        d.rounded_rectangle([bar_x, y + 26, bar_x + bw, y + 50], radius=12, fill=col)
        d.text((bar_x + bar_max_w + 22, y + 18), f"Rs. {round(stip/1000)}k/mo", font=load_font(28, bold=True), fill=WHITE)
        d.line([(PAD, y + 88), (W - PAD, y + 88)], fill=NAVY_RULE, width=1)
        y += 108

    draw_footer(d, "Source: State DME / Careers360 / CareerPaathshala (Dec 2026)", dark=True)
    img.save(OUT_DIR / "bond_vs_stipend_2026.png", "PNG", optimize=True)


def main() -> int:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    make_specialties_card()
    make_seat_increase_card()
    make_bond_stipend_card()
    print("X_CARDS_GENERATED:", sorted(f"{p.name} ({p.stat().st_size:,} B)" for p in OUT_DIR.glob("*.png")))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
