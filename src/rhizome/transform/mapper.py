"""Turn raw layers into schema-shaped GeoDataFrames, driven by configs/<customer>/mappings.yaml.

Per target asset the mapping can say:
  source:          raw layer to read
  id:              source field used to build the asset id
  fields:          target_column -> {field, transform, args}   (missing => NULL column)
  join:            attribute join to another raw layer (feeder reliability)
  feeder:          spatial feeder assignment from the span network (poles, transformers)
  decode_domains:  replace coded values with ArcGIS domain descriptions first

Unmapped source fields are kept in `extra_attributes` (JSON), so nothing is silently dropped.
Every run also returns `stats`: for each target field, how many source values were present
and how many of them could not be parsed (became NULL). That is the "was data lost?" ledger.
"""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any

import geopandas as gpd
import pandas as pd

from .schema import SCHEMAS
from .spatial import feeders_touching, fill_from_neighbours, nearest_line
from .transforms import TRANSFORMS, circuit_id, is_null, to_multilinestring

log = logging.getLogger(__name__)


def load_raw(raw_dir: Path, layer: str) -> tuple[gpd.GeoDataFrame, dict]:
    """Read a raw GeoJSON pull. Blank strings are treated as missing values."""
    gdf = gpd.read_file(raw_dir / f"{layer}.geojson")
    if gdf.crs is None:
        gdf = gdf.set_crs(4326)
    attrs = [c for c in gdf.columns if c != "geometry"]
    gdf[attrs] = gdf[attrs].replace(r"^\s*$", pd.NA, regex=True)
    meta_path = raw_dir / f"{layer}.metadata.json"
    meta = json.loads(meta_path.read_text()) if meta_path.exists() else {}
    return gdf, meta


def decode_domains(df: pd.DataFrame, meta: dict) -> pd.DataFrame:
    """Replace coded values with descriptions using field domains and subtypes/types."""
    df = df.copy()
    for f in meta.get("fields", []):
        dom = f.get("domain") or {}
        if dom.get("type") == "codedValue" and f["name"] in df:
            lookup = {c["code"]: c["name"] for c in dom.get("codedValues", [])}
            df[f["name"]] = df[f["name"]].map(lambda v: lookup.get(v, v))
    sub_field = meta.get("subtypeField") or meta.get("typeIdField")
    types = meta.get("subtypes") or meta.get("types") or []
    if sub_field and sub_field in df and types:
        lookup = {t.get("code", t.get("id")): t["name"] for t in types}
        df[sub_field] = df[sub_field].map(lambda v: lookup.get(v, v))
    return df


def _attribute_join(df: pd.DataFrame, spec: dict, raw_dir: Path, stats: dict) -> pd.DataFrame:
    right, _ = load_raw(raw_dir, spec["layer"])
    right = pd.DataFrame(right.drop(columns="geometry"))
    right["__rkey"] = right[spec["right_on"]].astype("string").str.strip()
    dupes = int(right["__rkey"].duplicated().sum())
    stats["join_right_duplicate_keys"] = dupes
    if dupes:
        log.warning("join: %d duplicate keys in %s; keeping the first of each", dupes, spec["layer"])
    right = right.drop_duplicates("__rkey")[["__rkey", *spec["fields"]]]
    right = right.rename(columns={c: f"__join__{c}" for c in spec["fields"]})

    left_key = df[spec["left_on"]].astype("string").str.strip()
    merged = df.assign(__lkey=left_key).merge(right, how="left", left_on="__lkey", right_on="__rkey")
    has_key = left_key.notna()
    matched = merged["__rkey"].notna()
    stats["join_rows_with_key"] = int(has_key.sum())
    stats["join_rows_matched"] = int(matched.sum())
    stats["join_right_keys_unused"] = int((~right["__rkey"].isin(set(left_key.dropna()))).sum())
    return merged.drop(columns=["__lkey", "__rkey"])


_FILL_CACHE: dict[tuple[str, str], tuple[pd.Series, pd.Series]] = {}


def apply_neighbour_fill(lines: pd.DataFrame, nf: dict, raw_dir: Path, layer: str) -> pd.Series:
    """Fill blank ids on `lines` in place (see spatial.fill_from_neighbours); returns the source labels.

    Computed once per raw pull and layer, so spans, poles and transformers all see
    the same filled ids without repeating the spatial work.
    """
    key = (str(raw_dir), layer)
    if key not in _FILL_CACHE:
        a, b = nf["circuit"]
        circuit = pd.Series([circuit_id(x, y) for x, y in zip(lines[a], lines[b])], index=lines.index)
        _FILL_CACHE[key] = fill_from_neighbours(
            lines, nf["field"], circuit, nf.get("touch_m", 1.0), nf.get("max_rounds", 10)
        )
    ids, source = _FILL_CACHE[key]
    lines[nf["field"]] = ids.values
    return source


def _assign_feeder(gdf: gpd.GeoDataFrame, spec: dict, raw_dir: Path, stats: dict) -> pd.DataFrame:
    """Spatial feeder assignment. Returns columns feeder_id, feeder_id_source (+ circuit check)."""
    lines, _ = load_raw(raw_dir, spec["layer"])
    if spec.get("neighbour_fill"):  # use the spans' filled ids, not only VEC's own
        apply_neighbour_fill(lines, spec["neighbour_fill"], raw_dir, spec["layer"])
    out = pd.DataFrame(index=gdf.index)

    if spec["method"] == "lines_within":
        ids, source = feeders_touching(
            gdf, lines, spec["line_field"], spec.get("tolerance_m", 3), spec.get("fallback_nearest_m", 30)
        )
        out["feeder_id"] = ids
        out["feeder_id_source"] = source
        n_feeders = ids.map(lambda v: len(v) if isinstance(v, list) else 0)
        stats["feeder_multi"] = int((n_feeders > 1).sum())

    elif spec["method"] == "nearest_line":
        check = spec.get("check_circuit")
        carry = list(check["line"]) if check else []
        near = nearest_line(gdf, lines, spec["line_field"], spec.get("max_distance_m", 30), carry)
        out["feeder_id"] = near[spec["line_field"]]
        out["feeder_id_source"] = near["distance_m"].map(
            lambda d: None if pd.isna(d) else f"nearest_span_within_{spec.get('max_distance_m', 30):g}m"
        )
        if check:
            # Cross-check: the asset's own substation+feeder vs the span it was matched to.
            own = [circuit_id(a, b) for a, b in zip(gdf[check["point"][0]], gdf[check["point"][1]])]
            span = [circuit_id(a, b) for a, b in zip(near[check["line"][0]], near[check["line"][1]])]
            out["circuit_attr"] = own
            out["circuit_match"] = [None if (a is None or b is None) else a == b for a, b in zip(own, span)]
            comparable = out["circuit_match"].notna()
            stats["circuit_compared"] = int(comparable.sum())
            stats["circuit_agree"] = int(out.loc[comparable, "circuit_match"].astype(bool).sum())

            # Fallback: no span nearby -> use the asset's OWN substation + feeder number.
            # Recorded by VEC, so not a guess; but circuit level ('43-3'), not a section ('43-3N2').
            if spec.get("fallback_own_circuit"):
                fill = out["feeder_id"].isna() & out["circuit_attr"].notna()
                out.loc[fill, "feeder_id"] = out.loc[fill, "circuit_attr"]
                out.loc[fill, "feeder_id_source"] = "own_substation_feeder (circuit level)"
                stats["feeder_filled_from_own_circuit"] = int(fill.sum())
    else:
        raise ValueError(f"unknown feeder method {spec['method']}")

    stats["feeder_assigned"] = int(out["feeder_id"].notna().sum())
    for label, n in out["feeder_id_source"].value_counts(dropna=False).items():
        stats[f"feeder_source:{label}"] = int(n)
    return out


def transform_asset(target: str, spec: dict, raw_dir: Path, customer: str) -> tuple[gpd.GeoDataFrame, dict]:
    schema = SCHEMAS[spec["target"]]
    raw, meta = load_raw(raw_dir, spec["source"])
    df = decode_domains(raw, meta) if spec.get("decode_domains") else raw.copy()
    stats: dict[str, Any] = {"rows_in": len(df)}

    fill_source = None
    if spec.get("neighbour_fill"):
        fill_source = apply_neighbour_fill(df, spec["neighbour_fill"], raw_dir, spec["source"])
        for label, n in fill_source.fillna("none").value_counts().items():
            stats[f"feeder_source:{label}"] = int(n)

    if spec.get("join"):
        df = _attribute_join(df, spec["join"], raw_dir, stats)

    out: dict[str, Any] = {}
    id_field = spec["id"]["field"]
    out["id"] = (customer + ":" + target + ":" + df[id_field].astype(str)).tolist()
    used = {id_field}
    field_stats = {}

    for col in schema.columns:
        m = (spec.get("fields") or {}).get(col.name)
        if not m or m.get("field") is None:
            out[col.name] = [None] * len(df)
            continue
        src = m["field"]
        src_col = "__join__" + src.removeprefix("join:") if src.startswith("join:") else src
        used.add(src_col)
        if src_col not in df:
            log.warning("%s.%s: source field %s missing", target, col.name, src_col)
            out[col.name] = [None] * len(df)
            continue
        fn = TRANSFORMS[m.get("transform", "identity")]
        args = m.get("args") or {}
        values = df[src_col].map(lambda v: fn(v, **args))
        out[col.name] = values.tolist()

        present = df[src_col].map(lambda v: not is_null(v))
        lost = present & values.isna()
        field_stats[col.name] = {
            "source_field": src,
            "source_present": int(present.sum()),
            "output_present": int(values.notna().sum()),
            "unparseable_to_null": int(lost.sum()),
            "unparseable_examples": df.loc[lost, src_col].astype(str).value_counts().head(8).to_dict(),
        }

    result = gpd.GeoDataFrame(out, geometry=list(df.geometry), crs="EPSG:4326")
    if fill_source is not None:
        result["feeder_id_source"] = fill_source.tolist()  # 'source', 'neighbour_fill_round_N' or NA

    if spec.get("feeder"):
        feeder = _assign_feeder(gpd.GeoDataFrame(df, geometry="geometry", crs="EPSG:4326"), spec["feeder"], raw_dir, stats)
        for c in feeder.columns:
            result[c] = feeder[c].tolist()
        field_stats["feeder_id"] = {"source_field": f"spatial:{spec['feeder']['layer']}",
                                    "output_present": int(result["feeder_id"].notna().sum())}

    if schema.geometry_type == "MultiLineString":
        result["geometry"] = result.geometry.map(to_multilinestring)

    extras = pd.DataFrame(df.drop(columns=[c for c in df.columns if c in used or c == "geometry" or c.startswith("__join__")]))
    result["extra_attributes"] = extras.apply(lambda r: json.dumps({k: v for k, v in r.items() if not is_null(v)}, default=str), axis=1).tolist()
    result["source_layer"] = spec["source"]

    stats["rows_out"] = len(result)
    stats["fields"] = field_stats
    stats["extra_columns"] = list(extras.columns)
    return result, stats