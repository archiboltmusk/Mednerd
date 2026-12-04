# Mednerd

Open-source, paywall-free NEET-PG / DNB / Deemed counselling, Net ROI, and State Eligibility workstation.

**Live:** https://archiboltmusk.github.io/Mednerd/

## Features (v2)
- **Seat Explorer:** Search and filter by AIR, category, quota (AIQ / DNB / Deemed), state, and service bond duration with Safe/Target/Reach bands.
- **Net ROI & Bond Trap Analyzer:** Compare up to 3 colleges side-by-side for 3-year total tuition vs. 3-year total stipend, service bond years, and seat-leaving penalties.
- **Choice List Builder:** Ordered preference list with **Smart Sort (Safe + ROI)**, local persistence, and CSV/JSON export.
- **State Quota & In-Service Engine:** Reflects the Jan 2025 Supreme Court domicile ruling and calculates boosted state scores from rural/remote service years.
- **Resident Reality Radar:** Hands-on exposure, weekly duty hours, toxicity ratings, and local report logging.
- **Rounds & Upgrade Simulator:** MCC Round 1–3 & Stray Vacancy deposit/forfeiture rules plus R1 → R2 upgrade probability.

## MCC PDF-to-JSON Parser
Extract closing ranks from official MCC or State allotment PDFs and paste the output into **Import MCC Data**:
```bash
pip install pdfplumber
python3 scripts/parse_mcc_pdf.py allotment_round1.pdf > seats.json
```
