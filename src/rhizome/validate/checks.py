"""QA checks on the processed output: did we lose data, is it plausible, does it hang together?

Produces a machine-readable dict and a markdown report a non-engineer can read.
"""

from __future__ import annotations

import json
from pathlib import Path

import geopandas as gpd
import pandas as pd

from rhizome.transform.schema import SCHEMAS, AssetSchema
from rhizome.transform.spatial import METRIC_CRS


def _null_rates(gdf: gpd.GeoDataFrame, schema: AssetSchema) -> dict[str, float]:
    return {c.name: round(float(gdf[c.name].isna().mean()), 4) for c in schema.columns}


def _range_violations(gdf: gpd.GeoDataFrame, schema: AssetSchema) -> dict[str, int]:
    out = {}
    for c in schema.columns:
        s = gdf[c.name]
        if c.allowed:
            out[c.name] = int((s.notna() & ~s.isin(c.allowed)).sum())
        elif c.min is not None or c.max is not None:
            num = pd.to_numeric(s, errors="coerce")
            bad = pd.Series(False, index=s.index)
            if c.min is not None:
                bad |= num < c.min
            if c.max is not None:
                bad |= num > c.max
            out[c.name] = int(bad.sum())
    return {k: v for k, v in out.items() if v}


def _geometry(gdf: gpd.GeoDataFrame, schema: AssetSchema, bbox: list[float] | None) -> dict:
    g = gdf.geometry
    res = {
        "null_or_empty": int((g.isna() | g.is_empty).sum()),
        "invalid": int((g.notna() & ~g.is_valid).sum()),
        "wrong_type": int((g.notna() & (g.geom_type != schema.geometry_type)).sum()),
    }
    if bbox:
        minx, miny, maxx, maxy = bbox
        b = g.bounds
        res["outside_service_bbox"] = int(((b.minx < minx) | (b.maxx > maxx) | (b.miny < miny) | (b.maxy > maxy)).sum())
    return res


def _span_checks(gdf: gpd.GeoDataFrame) -> dict:
    measured = gdf.to_crs(METRIC_CRS).length
    stated = pd.to_numeric(gdf["length_meters"], errors="coerce")
    ratio = stated / measured.where(measured > 0)
    s, f, c = (pd.to_numeric(gdf[k], errors="coerce") for k in ("saidi", "saifi", "caidi"))
    implied = s / f
    ok = c.notna() & implied.notna() & (c > 0)
    return {
        "length_stated_vs_geometry_median_ratio": None if ratio.dropna().empty else round(float(ratio.median()), 3),
        "length_off_by_more_than_25pct": int(((ratio - 1).abs() > 0.25).sum()),
        "caidi_not_equal_saidi_over_saifi_1pct": int((((c - implied).abs() / c) > 0.01)[ok].sum()),
        "spans_with_reliability": int(s.notna().sum()),
        "spans_without_reliability": int(s.isna().sum()),
        "distinct_feeders": int(gdf["feeder_id"].nunique()),
        "overhead_km": round(float(stated[gdf["placement"] == "Overhead"].sum() / 1000), 1),
        "underground_km": round(float(stated[gdf["placement"] == "Underground"].sum() / 1000), 1),
    }


def _feeder_checks(gdf: gpd.GeoDataFrame) -> dict:
    res = {"feeder_source": gdf["feeder_id_source"].fillna("none").value_counts().to_dict()}
    # list columns come back from Parquet as numpy arrays, so test for "list-like", not list
    listlike = gdf["feeder_id"].map(lambda v: hasattr(v, "__len__") and not isinstance(v, str))
    if listlike.any():
        n = gdf["feeder_id"].map(lambda v: len(v) if hasattr(v, "__len__") and not isinstance(v, str) else 0)
        res["assets_on_more_than_one_feeder"] = int((n > 1).sum())
    if "circuit_match" in gdf:
        m = gdf["circuit_match"].dropna().astype(bool)
        res["circuit_attribute_agrees_with_span"] = f"{int(m.sum())}/{len(m)} ({m.mean():.1%})" if len(m) else None
    return res


def validate(processed_dir: Path, raw_dir: Path, bbox: list[float] | None = None) -> dict:
    manifest = {}
    mpath = raw_dir / "manifest.json"
    if mpath.exists():
        manifest = {m["layer"]: m for m in json.loads(mpath.read_text())}

    report = {}
    for path in sorted(processed_dir.glob("*.parquet")):
        if path.stem not in SCHEMAS:
            continue
        gdf = gpd.read_parquet(path)
        schema = SCHEMAS[path.stem]
        src = gdf["source_layer"].iloc[0] if len(gdf) else None
        r = {
            "rows_server": manifest.get(src, {}).get("server_count"),
            "rows_pulled": manifest.get(src, {}).get("pulled_count"),
            "rows_output": len(gdf),
            "duplicate_ids": int(gdf["id"].duplicated().sum()),
            "null_rates": _null_rates(gdf, schema),
            "range_violations": _range_violations(gdf, schema),
            "geometry": _geometry(gdf, schema, bbox),
        }
        if schema.name == "Span":
            r["span_checks"] = _span_checks(gdf)
        if "feeder_id_source" in gdf:
            r["feeder_checks"] = _feeder_checks(gdf)
        report[schema.name] = r
    return report


def to_markdown(report: dict, transform_stats: dict | None = None) -> str:
    lines = ["# QA report", ""]
    for asset, r in report.items():
        lines += [f"## {asset}", ""]
        lines.append(f"- Rows: server {r['rows_server']}, pulled {r['rows_pulled']}, output {r['rows_output']}")
        lines.append(f"- Duplicate ids: {r['duplicate_ids']}")
        lines.append("- Empty values per field:")
        for k, v in r["null_rates"].items():
            lines.append(f"  - {k}: {v:.1%}")
        if r["range_violations"]:
            lines.append(f"- Values outside expected range: {r['range_violations']}")
        lines.append(f"- Geometry: {r['geometry']}")
        for key in ("span_checks", "feeder_checks"):
            if key in r:
                lines.append(f"- {key.replace('_', ' ').capitalize()}:")
                for k, v in r[key].items():
                    lines.append(f"  - {k}: {v}")
        stats = (transform_stats or {}).get(asset)
        if stats:
            lost = {f: s for f, s in stats.get("fields", {}).items() if s.get("unparseable_to_null")}
            if lost:
                lines.append("- Values present in source but unparseable (set to NULL):")
                for f, s in lost.items():
                    lines.append(f"  - {f} ({s['source_field']}): {s['unparseable_to_null']}  e.g. {s['unparseable_examples']}")
            for k in ("join_rows_with_key", "join_rows_matched", "join_right_duplicate_keys", "join_right_keys_unused"):
                if k in stats:
                    lines.append(f"- {k}: {stats[k]}")
        lines.append("")
    return "\n".join(lines)
