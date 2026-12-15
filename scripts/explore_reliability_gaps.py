"""Why do 24% of spans have no reliability, and how much can two safe methods recover?

Read-only: prints numbers, changes nothing in data/processed or the pipeline.

Method 1, neighbour fill: a span with a blank gs_feeder_id takes the id of the spans
it touches, but only if they all agree on ONE id and that id belongs to the span's
own substation + feeder number (e.g. id 43-3N2 for circuit 43-3).

Method 2, line-section table: the reliability service also has table 8 ('For GIS$',
~10,211 line sections such as '13-3-1C2'). We try a few ways to turn a line section
into a gs_feeder_id, PROVE the right one by rebuilding SAIDI for ids that layer 0
already has (they must agree), and only then count what it would add.

Usage (from the project root):  python scripts/explore_reliability_gaps.py
"""

import json
import sys
from pathlib import Path

import geopandas as gpd
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from rhizome.cli import raw_dir_for  # noqa: E402
from rhizome.extract.arcgis import ArcGISClient, save_raw  # noqa: E402
from rhizome.transform.transforms import circuit_id  # noqa: E402

TABLE8 = ("https://services6.arcgis.com/xcyrEMQ4nxKC9P7Y/arcgis/rest/services/"
          "VEC_Reliability_Map_Five_Categories_w_Capital_Spend_WFL1/FeatureServer/8")
METRIC = 32145
TOUCH_M = 1.0

raw = raw_dir_for("vec")
spans = gpd.read_file(raw / "spans_distribution.geojson")
rel = gpd.read_file(raw / "spans_by_feederid.geojson")
spans = spans.replace(r"^\s*$", pd.NA, regex=True)
spans["gs_feeder_id"] = spans["gs_feeder_id"].astype("string").str.strip()
rel_ids = set(rel["gs_feeder_id"].astype(str).str.strip())
spans["circuit"] = [circuit_id(a, b) for a, b in zip(spans["gs_substation"], spans["gs_feeder_number"])]

has_id = spans["gs_feeder_id"].notna()
matched = spans["gs_feeder_id"].isin(rel_ids)
print("=== Starting point ===")
print(f"spans: {len(spans):,} | blank gs_feeder_id: {(~has_id).sum():,} | "
      f"id not in reliability: {(has_id & ~matched).sum():,} | matched: {matched.sum():,}")

# ---------------- Method 1: neighbour fill ----------------
print("\n=== Method 1: neighbour fill for blank gs_feeder_id ===")
g = spans.to_crs(METRIC)
fid = spans["gs_feeder_id"].copy()
source = pd.Series(pd.NA, index=spans.index, dtype="string")
ambiguous_total = 0
for rnd in range(1, 6):
    todo = fid.isna()
    if not todo.any():
        break
    known = g.loc[fid.notna(), ["geometry"]].assign(nid=fid[fid.notna()])
    blank = g.loc[todo, ["geometry"]].copy()
    blank["geometry"] = blank.buffer(TOUCH_M)
    blank["bid"] = blank.index
    hits = gpd.sjoin(blank, known, predicate="intersects")
    cand = hits.groupby("bid")["nid"].agg(lambda s: sorted(set(s)))
    filled = 0
    for i, ids in cand.items():
        circ = spans.at[i, "circuit"]
        circ = circ if isinstance(circ, str) else None  # pandas stores a missing circuit as NaN
        ok = [x for x in ids if circ and str(x).startswith(circ)]
        if len(ok) == 1 and len(ids) == 1:
            fid.at[i] = ok[0]
            source.at[i] = f"neighbour_round_{rnd}"
            filled += 1
        elif len(ids) > 1:
            ambiguous_total += 1
    print(f"round {rnd}: filled {filled:,}")
    if filled == 0:
        break
gained1 = (source.notna() & fid.isin(rel_ids)).sum()
print(f"blank ids filled: {source.notna().sum():,} | still blank: {fid.isna().sum():,} | "
      f"skipped (touch several sections): {ambiguous_total:,}")
print(f"of the filled, found in reliability layer 0: {gained1:,}")

# ---------------- Method 2: line-section table ----------------
print("\n=== Method 2: table 8 'For GIS$' (line sections) ===")
t8_path = raw / "reliability_line_sections.geojson"
if not t8_path.exists():
    pull = ArcGISClient().fetch("reliability_line_sections", TABLE8)
    entry = save_raw(pull, raw)
    print(f"downloaded table 8: {entry['pulled_count']:,}/{entry['server_count']:,}")
t8 = pd.DataFrame([f["properties"] for f in json.loads(t8_path.read_text())["features"]])
t8["base"] = t8["Line_Section"].astype(str).str.strip().str.split(" ").str[0]
parts = t8["base"].str.split("-")

candidates = {
    "drop 2nd dash (13-3-1C2 -> 13-31C2)": parts.map(lambda p: f"{p[0]}-{p[1]}{''.join(p[2:])}" if len(p) >= 3 else "-".join(p)),
    "as written (13-3-1C2)": t8["base"],
}
unmatched_ids = set(fid[fid.notna() & ~fid.isin(rel_ids)])
best = None
for name, key in candidates.items():
    keys = set(key)
    in_rel, in_gap = len(keys & rel_ids), len(keys & unmatched_ids)
    print(f"- {name}: overlaps layer 0 ids {in_rel:,} | overlaps unmatched span ids {in_gap:,}")
    if best is None or in_rel > best[2]:
        best = (name, key, in_rel)

name, key, _ = best
t8["fid"] = key
num = lambda c: pd.to_numeric(t8[c], errors="coerce")
agg = (t8.assign(m=num("Number_of_Members"), h=num("Total_5_Year_Customer_Hours_Out"), o=num("Sum_of__NumberOut"))
         .groupby("fid")[["m", "h", "o"]].sum())
agg["SAIDI_t8"] = agg["h"] / agg["m"]
agg["SAIFI_t8"] = agg["o"] / agg["m"]
r0 = rel.set_index(rel["gs_feeder_id"].astype(str).str.strip())[["SAIDI", "SAIFI"]].astype(float)
both = agg.join(r0, how="inner")
saidi_ok = ((both["SAIDI_t8"] - both["SAIDI"]).abs() <= 0.01 * both["SAIDI"].abs().clip(lower=1e-9)).mean() if len(both) else float("nan")
saifi_ok = ((both["SAIFI_t8"] - both["SAIFI"]).abs() <= 0.01 * both["SAIFI"].abs().clip(lower=1e-9)).mean() if len(both) else float("nan")
print(f"\nbest key: {name}")
print(f"proof on {len(both):,} ids present in both: SAIDI agrees within 1% for {saidi_ok:.1%}, SAIFI for {saifi_ok:.1%}")

new_ids = set(agg.index) - rel_ids
gain2 = fid.isin(new_ids).sum()
print(f"ids table 8 adds beyond layer 0: {len(new_ids):,} | spans that would gain reliability: {gain2:,}")

# ---------------- Combined ----------------
total_after = (fid.isin(rel_ids) | fid.isin(new_ids)).sum()
print("\n=== Combined (method 1 + method 2) ===")
print(f"spans with reliability: {matched.sum():,} -> {total_after:,} "
      f"({matched.mean():.1%} -> {total_after / len(spans):.1%})")
print("\nRule: apply method 2 only if the proof line is near 100%. Otherwise the key or the period differs.")