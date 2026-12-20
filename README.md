# Mednerd

Open-source, paywall-free NEET-PG / DNB / Deemed counselling, Net ROI, Marks-vs-Rank &amp; Eligibility workstation.

**Live:** https://archiboltmusk.github.io/Mednerd/

## Features (v6 — Open-Source NEET-PG Counselling + Upgrades)
- **Seat Explorer &amp; Seat Matrix:** Search and filter by AIR, category, quota (AIQ / DNB / Deemed), state, branch, degree, In-Service eligibility, and service bond with **R1 → R2 → R3** closing ranks, **2025 vs 2026** shift, and **Seat Increase** indicators.
- **Rank Scan (Marks → AIR Predictor):** Convert NEET-PG scores (720-mark 2026 scale or 800-mark 2024/2025 scale) with difficulty calibration into estimated AIR ranges.
- **Net ROI &amp; Bond Trap Analyzer:** Compare up to 3 colleges side-by-side for 3-year total tuition vs. 3-year total stipend, service bond years, and seat-leaving penalties.
- **Multi-List Choice Builder:** Create and rename multiple choice lists, **Smart Sort (Safe + ROI)**, local persistence, and CSV/JSON export.
- **State Quota &amp; In-Service Engine:** Reflects the Jan 2025 Supreme Court domicile ruling and calculates boosted state scores from rural/remote service years.
- **Resident Reality Radar:** Hands-on exposure, weekly duty hours, toxicity ratings, and local report logging.
- **Counselling Timeline, Notices &amp; Upgrade Simulator:** MCC &amp; State portal links, round-by-round deposit/forfeiture rules, and R1 → R2 upgrade probability.

## Auto-Load Dataset &amp; MCC PDF Parser
`index.html` automatically loads `data/seats.json` on startup. To update it from any official MCC or State allotment PDF:
```bash
pip install pdfplumber
python3 scripts/parse_mcc_pdf.py allotment_r2.pdf --round R2 --out data/seats.json
```
Or trigger the **Update Mednerd Seat Data** GitHub Action directly from the **Actions** tab.
