"""Spatial joins used to give point assets a feeder id from the span network.

Poles and transformers in the VEC data have no feeder id that matches the
reliability data, but every one of them sits on (or next to) a span that does.
All distance work is done in a metric CRS (Vermont State Plane, metres).
"""

from __future__ import annotations

import geopandas as gpd
import pandas as pd

METRIC_CRS = 32145  # NAD83 / Vermont State Plane (metres)


def _lines(lines: gpd.GeoDataFrame, field: str, extra: list[str] | None = None) -> gpd.GeoDataFrame:
    cols = [field, *(extra or [])]
    out = lines[cols + ["geometry"]].copy()
    out = out[out[field].notna() & out.geometry.notna()]
    out[field] = out[field].astype(str).str.strip()
    return out.to_crs(METRIC_CRS)


def feeders_touching(
    points: gpd.GeoDataFrame,
    lines: gpd.GeoDataFrame,
    line_field: str,
    tolerance_m: float = 3.0,
    fallback_nearest_m: float | None = 30.0,
) -> tuple[pd.Series, pd.Series]:
    """For each point: every distinct line_field value of lines within tolerance_m.

    Points with no line that close fall back to the single nearest line within
    fallback_nearest_m. Returns (list-of-ids Series, source label Series).
    """
    pts = points[["geometry"]].to_crs(METRIC_CRS)
    pts["_pid"] = points.index
    lns = _lines(lines, line_field)

    ids = pd.Series([None] * len(points), index=points.index, dtype=object)
    source = pd.Series([None] * len(points), index=points.index, dtype=object)

    buf = pts.copy()
    buf["geometry"] = pts.buffer(tolerance_m)
    hits = gpd.sjoin(buf, lns, predicate="intersects", how="inner")
    touch = hits.groupby("_pid")[line_field].agg(lambda s: sorted(set(s)))
    ids.loc[touch.index] = touch.values
    source.loc[touch.index] = f"span_within_{tolerance_m:g}m"

    missing = points.index.difference(touch.index)
    if fallback_nearest_m and len(missing):
        near = gpd.sjoin_nearest(
            pts.loc[missing], lns, max_distance=fallback_nearest_m, distance_col="_dist", how="inner"
        )
        near = near.sort_values("_dist").groupby("_pid")[line_field].first()
        ids.loc[near.index] = [[v] for v in near.values]
        source.loc[near.index] = f"nearest_span_within_{fallback_nearest_m:g}m"
    return ids, source


def fill_from_neighbours(
    lines: gpd.GeoDataFrame,
    field: str,
    circuit: pd.Series,
    touch_m: float = 1.0,
    max_rounds: int = 10,
) -> tuple[pd.Series, pd.Series]:
    """Fill blank `field` on lines from the lines they touch.

    A blank line takes a neighbour's id only when every touching line with an id
    agrees on ONE id and that id starts with the line's own circuit (e.g. '43-3').
    Repeats so fills can spread along a run of blank lines. Lines touching two
    different ids are left blank on purpose. Returns (filled ids, source label).
    """
    ids = lines[field].astype("string").str.strip()
    source = pd.Series(pd.NA, index=lines.index, dtype="string")
    source[ids.notna()] = "source"
    geom = lines[["geometry"]].to_crs(METRIC_CRS)
    for rnd in range(1, max_rounds + 1):
        blank = ids.isna()
        if not blank.any():
            break
        known = geom.loc[~blank].assign(nid=ids[~blank])
        buf = geom.loc[blank].copy()
        buf["geometry"] = buf.buffer(touch_m)
        buf["bid"] = buf.index
        hits = gpd.sjoin(buf, known, predicate="intersects")
        cand = hits.groupby("bid")["nid"].agg(lambda s: sorted(set(s)))
        filled = 0
        for i, found in cand.items():
            circ = circuit.get(i)
            if len(found) == 1 and isinstance(circ, str) and found[0].startswith(circ):
                ids.at[i] = found[0]
                source.at[i] = f"neighbour_fill_round_{rnd}"
                filled += 1
        if filled == 0:
            break
    return ids, source


def nearest_line(
    points: gpd.GeoDataFrame,
    lines: gpd.GeoDataFrame,
    line_field: str,
    max_distance_m: float = 30.0,
    carry: list[str] | None = None,
) -> pd.DataFrame:
    """Nearest line within max_distance_m for each point.

    Returns a frame indexed like `points` with line_field, the `carry` columns of
    that line and the distance in metres (NaN where nothing was close enough).
    """
    pts = points[["geometry"]].to_crs(METRIC_CRS)
    pts["_pid"] = points.index
    lns = _lines(lines, line_field, carry)
    near = gpd.sjoin_nearest(pts, lns, max_distance=max_distance_m, distance_col="distance_m", how="inner")
    near = near.sort_values("distance_m").drop_duplicates("_pid").set_index("_pid")
    cols = [line_field, *(carry or []), "distance_m"]
    return near[cols].reindex(points.index)