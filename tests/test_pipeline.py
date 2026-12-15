"""End-to-end test on a tiny synthetic VEC-shaped dataset (no network)."""

import json

import geopandas as gpd
import pandas as pd
from shapely.geometry import LineString, Point

from rhizome.transform.mapper import transform_asset
from rhizome.validate.checks import validate

MAPPINGS = {
    "poles": {
        "source": "poles", "target": "Pole", "id": {"field": "gs_guid"},
        "fields": {
            "height_meters": {"field": "gs_height", "transform": "feet_to_meters"},
            "age": {"field": "gs_year_manufactured", "transform": "age_from_year"},
            "load_class": {"field": "gs_class", "transform": "str", "args": {"null_values": ["UNK"]}},
        },
        "feeder": {"method": "lines_within", "layer": "spans_distribution", "line_field": "gs_feeder_id",
                   "tolerance_m": 3, "fallback_nearest_m": 30,
                   "neighbour_fill": {"field": "gs_feeder_id", "circuit": ["gs_substation", "gs_feeder_number"], "touch_m": 1, "max_rounds": 10}},
    },
    "transformers": {
        "source": "transformers", "target": "Transformer", "id": {"field": "OBJECTID"},
        "fields": {"rated_kva": {"field": "gs_rated_kva", "transform": "kva"}},
        "feeder": {"method": "nearest_line", "layer": "spans_distribution", "line_field": "gs_feeder_id",
                   "max_distance_m": 30, "fallback_own_circuit": True,
                   "check_circuit": {"point": ["gs_substation", "gs_feeder_number"],
                                     "line": ["gs_substation", "gs_feeder_number"]}},
    },
    "spans": {
        "source": "spans_distribution", "target": "Span", "id": {"field": "gs_guid"},
        "neighbour_fill": {"field": "gs_feeder_id", "circuit": ["gs_substation", "gs_feeder_number"],
                           "touch_m": 1, "max_rounds": 10},
        "join": {"layer": "spans_by_feederid", "left_on": "gs_feeder_id", "right_on": "gs_feeder_id",
                 "fields": ["SAIDI", "SAIFI", "CAIDI"]},
        "fields": {
            "length_meters": {"field": "gs_line_defined_length", "transform": "feet_to_meters"},
            "feeder_id": {"field": "gs_feeder_id", "transform": "str"},
            "saidi": {"field": "join:SAIDI", "transform": "float"},
            "saifi": {"field": "join:SAIFI", "transform": "float"},
            "caidi": {"field": "join:CAIDI", "transform": "float"},
            "placement": {"field": "SubtypePhase", "transform": "placement",
                          "args": {"prefix_map": {"1-": "Overhead", "3-": "Underground"}}},
        },
    },
}


def _write(raw, name, gdf):
    gdf.to_file(raw / f"{name}.geojson", driver="GeoJSON")


def make_raw(raw):
    raw.mkdir(parents=True)
    # Two spans meeting at a shared pole, on different feeder sections of circuit 06-2.
    a, b, c = (-72.5, 44.6), (-72.499, 44.6), (-72.498, 44.6)
    spans = gpd.GeoDataFrame(
        {"gs_guid": ["s1", "s2", "s3"], "gs_feeder_id": ["06-2A", "06-2A1", None],
         "gs_substation": ["6", "6", "6"], "gs_feeder_number": ["2", "2", "2"],
         "SubtypePhase": ["1-1", "3-3", ""], "gs_line_defined_length": [262.0, 262.0, 10.0]},
        geometry=[LineString([a, b]), LineString([b, c]), LineString([c, (-72.4979, 44.6)])], crs=4326)
    poles = gpd.GeoDataFrame(
        {"gs_guid": ["p1", "p2", "p3", "p4"], "gs_height": ["40", "", ">95", "35"],
         "gs_year_manufactured": ["1996", "0", "2010", "2001"], "gs_class": ["3", "UNK", "H1", "4"]},
        geometry=[Point(a), Point(b), Point(-72.0, 44.0), Point(-72.49795, 44.6)], crs=4326)
    tx = gpd.GeoDataFrame(
        {"OBJECTID": [1, 2, 3], "gs_rated_kva": ["25", "37.5", "10"], "gs_substation": ["6", "7", "9"],
         "gs_feeder_number": ["2", "1", "4"]},
        geometry=[Point(-72.4995, 44.60005), Point(-72.4985, 44.6), Point(-72.0, 44.0)], crs=4326)
    rel = gpd.GeoDataFrame(
        {"gs_feeder_id": ["06-2A", "06-2A1", "99-9Z"], "SAIDI": [23.38, 7.83, 1.0],
         "SAIFI": [5.6, 3.0, 1.0], "CAIDI": [4.175, 2.61, 1.0]},
        geometry=[None, None, None], crs=4326)
    for n, g in {"spans_distribution": spans, "poles": poles, "transformers": tx, "spans_by_feederid": rel}.items():
        _write(raw, n, g)
    manifest = [{"layer": n, "server_count": k, "pulled_count": k, "complete": True}
                for n, k in {"spans_distribution": 3, "poles": 4, "transformers": 3, "spans_by_feederid": 3}.items()]
    (raw / "manifest.json").write_text(json.dumps(manifest))


def test_pipeline(tmp_path):
    raw, out = tmp_path / "raw", tmp_path / "processed"
    make_raw(raw)
    out.mkdir()
    results = {}
    for target, spec in MAPPINGS.items():
        gdf, stats = transform_asset(target, spec, raw, "vec")
        gdf.to_parquet(out / f"{spec['target']}.parquet")
        results[spec["target"]] = (gdf, stats)

    poles, pstats = results["Pole"]
    assert poles.loc[0, "height_meters"] == 12.192
    assert poles.loc[1, "feeder_id"] == ["06-2A", "06-2A1"]          # shared pole, two sections
    assert poles.loc[2, "feeder_id"] is None                          # far away -> no feeder
    assert pd.isna(poles.loc[2, "height_meters"])                      # '>95' -> NULL
    assert pstats["fields"]["height_meters"]["unparseable_to_null"] == 1
    assert list(poles.loc[3, "feeder_id"]) == ["06-2A1"]             # pole on a span whose id was filled

    spans, sstats = results["Span"]
    assert list(spans["placement"].iloc[:2]) == ["Overhead", "Underground"]
    assert pd.isna(spans.loc[2, "placement"])
    assert spans.loc[0, "saidi"] == 23.38
    assert spans.loc[2, "feeder_id"] == "06-2A1"                     # blank id filled from neighbour
    assert spans.loc[2, "feeder_id_source"] == "neighbour_fill_round_1"
    assert spans.loc[2, "saidi"] == 7.83                              # so it now gets reliability
    assert sstats["join_rows_matched"] == 3 and sstats["join_right_keys_unused"] == 1

    tx, tstats = results["Transformer"]
    assert tx.loc[0, "feeder_id"] == "06-2A"
    assert list(tx["circuit_match"].iloc[:2]) == [True, False]
    assert tx.loc[2, "feeder_id"] == "09-4"                           # far away -> own circuit
    assert tx.loc[2, "feeder_id_source"] == "own_substation_feeder (circuit level)"
    assert tstats["feeder_filled_from_own_circuit"] == 1

    report = validate(out, raw, [-73.6, 44.0, -71.4, 45.1])
    assert report["Span"]["span_checks"]["spans_with_reliability"] == 3
    assert report["Pole"]["feeder_checks"]["assets_on_more_than_one_feeder"] >= 1