"""Export Mednerd CSV/JSON allotment snapshots to compressed Parquet for DuckDB-Wasm.

Run:
    python3 scripts/export_parquet.py
Outputs:
    data/parquet/allotments_summary.parquet
    data/parquet/closing_ranks.parquet
"""
from __future__ import annotations

import csv
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LATEST_DIR = ROOT / "data" / "latest"
OUT_DIR = ROOT / "data" / "parquet"


def export_csv_to_parquet(csv_path: Path, out_path: Path) -> int:
    import pandas as pd  # noqa: PLC0415

    df = pd.read_csv(csv_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    df.to_parquet(out_path, engine="pyarrow", compression="zstd", index=False)
    return len(df)


def export_json_to_parquet(json_path: Path, out_path: Path) -> int:
    import pandas as pd  # noqa: PLC0415

    payload = json.loads(json_path.read_text(encoding="utf-8"))
    if isinstance(payload, dict):
        rows = payload.get("records") or payload.get("data") or payload.get("colleges") or [payload]
    else:
        rows = payload
    df = pd.json_normalize(rows)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    df.to_parquet(out_path, engine="pyarrow", compression="zstd", index=False)
    return len(df)


def main() -> int:
    csv_in = LATEST_DIR / "allotments_summary.csv"
    json_in = LATEST_DIR / "closing_ranks.json"
    exported = 0

    try:
        import pyarrow  # noqa: F401, PLC0415
    except ImportError:
        print("pyarrow not installed; writing compact JSONL manifest fallback.")
        OUT_DIR.mkdir(parents=True, exist_ok=True)
        if csv_in.exists():
            with csv_in.open(encoding="utf-8") as f:
                rows = list(csv.DictReader(f))
            (OUT_DIR / "allotments_summary.jsonl").write_text(
                "\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + ("\n" if rows else ""),
                encoding="utf-8",
            )
            print(f"Exported {len(rows)} rows -> allotments_summary.jsonl")
            exported += 1
        return 0 if exported else 1

    if csv_in.exists():
        n = export_csv_to_parquet(csv_in, OUT_DIR / "allotments_summary.parquet")
        print(f"Exported {n} rows -> data/parquet/allotments_summary.parquet")
        exported += 1
    if json_in.exists():
        n = export_json_to_parquet(json_in, OUT_DIR / "closing_ranks.parquet")
        print(f"Exported {n} rows -> data/parquet/closing_ranks.parquet")
        exported += 1

    if not exported:
        print(f"No source files found in {LATEST_DIR}")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
