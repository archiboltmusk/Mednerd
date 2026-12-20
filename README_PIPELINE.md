# Mednerd Auto-Scrape Pipeline (Zero Server Cost)

Drop these folders directly into `archiboltmusk/Mednerd` on GitHub.

## What Runs Automatically
Every 12 hours (`08:30 IST` and `20:30 IST`), **GitHub Actions** runs:
1. `scraper/fetch_official_pdfs.py` — polls MCC, NMC, and WBMCC for new/updated seat-matrix, allotment, and schedule PDFs, deduplicating by SHA-256 so unchanged files are skipped.
2. `scraper/parse_and_normalize.py` — extracts tables (`pdfplumber` with `pypdf` fallback), canonicalizes college and quota names, computes round-wise opening/closing ranks, and writes `data/archive/latest/closing_ranks.json` + `data/archive/latest/allotments_summary.csv`.
3. Auto-commits only when data actually changes (triggering GitHub Pages rebuild automatically).

## 3-Step Setup
1. Copy `scraper/`, `.github/workflows/auto_scrape.yml`, and `data/` into the root of `archiboltmusk/Mednerd`.
2. Push to `main`.
3. Go to **GitHub → Actions → Mednerd Auto-Scrape & Normalize → Run workflow** to trigger your first manual run and verify `data/archive/latest/closing_ranks.json`.
