"""Command line entry point.

    python -m rhizome.cli extract   vec
    python -m rhizome.cli transform vec [--raw-date 2026-12-14]
    python -m rhizome.cli validate  vec
    python -m rhizome.cli all       vec
"""

from __future__ import annotations

import argparse
import json
import logging
import time
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
CONFIGS = ROOT / "configs"
DATA = ROOT / "data"

log = logging.getLogger("rhizome")


def load_config(customer: str, name: str) -> dict:
    return yaml.safe_load((CONFIGS / customer / f"{name}.yaml").read_text())


def raw_dir_for(customer: str, raw_date: str | None = None) -> Path:
    base = DATA / "raw" / customer
    if raw_date:
        return base / raw_date
    dirs = sorted(p for p in base.iterdir() if p.is_dir()) if base.exists() else []
    if not dirs:
        raise SystemExit(f"No raw pulls in {base}. Run `extract {customer}` first.")
    return dirs[-1]


def cmd_extract(customer: str) -> Path:
    from rhizome.extract.arcgis import ArcGISClient, save_raw

    cfg = load_config(customer, "sources")
    out = DATA / "raw" / customer / time.strftime("%Y-%m-%d")
    client = ArcGISClient()
    manifest = []
    for name, layer in cfg["layers"].items():
        pull = client.fetch(name, layer["url"], layer.get("where", "1=1"))
        manifest.append(save_raw(pull, out))
        log.info("saved %s: %d/%d complete=%s", name, len(pull.features), pull.server_count, pull.complete)
    (out / "manifest.json").write_text(json.dumps(manifest, indent=2))
    bad = [m["layer"] for m in manifest if not m["complete"]]
    if bad:
        raise SystemExit(f"Incomplete pulls: {bad}. Re-run extract before transforming.")
    return out


def cmd_transform(customer: str, raw_date: str | None = None) -> Path:
    from rhizome.transform.mapper import transform_asset

    raw_dir = raw_dir_for(customer, raw_date)
    out = DATA / "processed" / customer
    reports = DATA / "reports" / customer
    out.mkdir(parents=True, exist_ok=True)
    reports.mkdir(parents=True, exist_ok=True)
    all_stats = {}
    for target, spec in load_config(customer, "mappings").items():
        gdf, stats = transform_asset(target, spec, raw_dir, customer)
        gdf.to_parquet(out / f"{spec['target']}.parquet")
        all_stats[spec["target"]] = stats
        log.info("%s -> %d rows", spec["target"], len(gdf))
    (reports / "transform_stats.json").write_text(json.dumps(all_stats, indent=2, default=str))
    return out


def cmd_validate(customer: str, raw_date: str | None = None) -> Path:
    from rhizome.validate.checks import to_markdown, validate

    raw_dir = raw_dir_for(customer, raw_date)
    bbox = load_config(customer, "sources").get("service_bbox")
    reports = DATA / "reports" / customer
    reports.mkdir(parents=True, exist_ok=True)
    report = validate(DATA / "processed" / customer, raw_dir, bbox)
    stats_path = reports / "transform_stats.json"
    stats = json.loads(stats_path.read_text()) if stats_path.exists() else {}
    (reports / "qa_report.json").write_text(json.dumps(report, indent=2, default=str))
    md = to_markdown(report, stats)
    (reports / "qa_report.md").write_text(md)
    print(md)
    return reports


def main() -> None:
    p = argparse.ArgumentParser(prog="rhizome")
    p.add_argument("command", choices=["extract", "transform", "validate", "all"])
    p.add_argument("customer")
    p.add_argument("--raw-date", help="YYYY-MM-DD folder under data/raw/<customer>; default latest")
    p.add_argument("-v", "--verbose", action="store_true")
    a = p.parse_args()
    logging.basicConfig(level=logging.DEBUG if a.verbose else logging.INFO, format="%(levelname)s %(message)s")

    if a.command in ("extract", "all"):
        cmd_extract(a.customer)
    if a.command in ("transform", "all"):
        cmd_transform(a.customer, a.raw_date)
    if a.command in ("validate", "all"):
        cmd_validate(a.customer, a.raw_date)


if __name__ == "__main__":
    main()
