"""Download all VEC layers and print a quick profile.

Thin wrapper around the pipeline's extract step (same code, same output) plus the
exploratory checks we used to decide the mapping.

Usage (from the project root, with the .venv active):
    python scripts/download_vec.py

Output (data/raw/vec/<date>/):
    <layer>.geojson         all features, lon/lat (EPSG:4326), values exactly as served
    <layer>.metadata.json   fields, coded-value domains, subtypes
    <layer>_sample.csv      first 200 rows (attributes only) for a quick look
    manifest.json           server count vs pulled count per layer
"""

import json
import logging
import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))  # works even without `pip install -e .`

from rhizome.cli import cmd_extract  # noqa: E402


def load_attributes(raw_dir: Path, layer: str) -> pd.DataFrame:
    fc = json.loads((raw_dir / f"{layer}.geojson").read_text())
    df = pd.DataFrame([f.get("properties") or {} for f in fc["features"]])
    return df.replace(r"^\s*$", pd.NA, regex=True)  # blank strings count as missing


def profile(raw_dir: Path) -> None:
    manifest = json.loads((raw_dir / "manifest.json").read_text())
    print("\n================ Manifest ================")
    for m in manifest:
        print(f"  {m['layer']:<20} server {m['server_count']:>7}  pulled {m['pulled_count']:>7}  complete={m['complete']}")

    frames = {m["layer"]: load_attributes(raw_dir, m["layer"]) for m in manifest}
    for name, df in frames.items():
        df.head(200).to_csv(raw_dir / f"{name}_sample.csv", index=False)
        print(f"\n{name}: missing values per field, % (nulls + blank strings)")
        print("  " + (df.isna().mean() * 100).round(1).to_string().replace("\n", "\n  "))

    spans, rel = frames["spans_distribution"], frames["spans_by_feederid"]
    poles, tx = frames["poles"], frames["transformers"]
    print("\n================ Checks for the mapping ================")

    rel_ids = rel["gs_feeder_id"].dropna().astype(str).str.strip()
    span_ids = spans["gs_feeder_id"].dropna().astype(str).str.strip()
    matched = span_ids.isin(set(rel_ids))
    print(f"[reliability] rows {len(rel)}, distinct gs_feeder_id {rel_ids.nunique()}, duplicated {rel_ids.duplicated().sum()}")
    print(f"[join] spans with gs_feeder_id: {len(span_ids)}/{len(spans)}; found in reliability: {matched.sum()} ({matched.mean():.1%})")
    print("[join] unmatched span ids, e.g.:", span_ids[~matched].unique()[:10].tolist())
    print(f"[join] reliability ids with no span: {len(set(rel_ids) - set(span_ids))}")

    s, f, c = (pd.to_numeric(rel[k], errors="coerce") for k in ("SAIDI", "SAIFI", "CAIDI"))
    cust = pd.to_numeric(rel["Total_Five_Year_Cust_Out"], errors="coerce")
    members = pd.to_numeric(rel["TotalMembers"], errors="coerce")
    print(f"[reliability] CAIDI = SAIDI/SAIFI within 1%: {((c - s / f).abs() / c < 0.01).mean():.1%}")
    print(f"[reliability] SAIDI = CustOut/Members within 1%: {((s - cust / members).abs() / s < 0.01).mean():.1%}")

    print("\n[spans] SubtypePhase:\n" + spans["SubtypePhase"].value_counts(dropna=False).to_string())
    print("\n[poles] gs_height (top 25):\n" + poles["gs_height"].value_counts(dropna=False).head(25).to_string())
    yr = pd.to_numeric(poles["gs_year_manufactured"], errors="coerce")
    print(f"[poles] year min {yr.min()}, max {yr.max()}, outside 1900-2026: {((yr < 1900) | (yr > 2026)).sum()}")
    print("\n[transformers] gs_rated_kva (top 25):\n" + tx["gs_rated_kva"].value_counts(dropna=False).head(25).to_string())


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    out = cmd_extract("vec")
    profile(out)
    print(f"\nDone. Files in {out}")
