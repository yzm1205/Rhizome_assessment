"""Generic ArcGIS REST FeatureServer layer extractor.

Knows nothing about any customer: it is given a layer URL and returns every
feature plus the layer metadata (fields, coded-value domains, subtypes).

Strategy
--------
1. GET <layer>?f=json           -> metadata (fields, maxRecordCount, paging support)
2. GET <layer>/query count only -> server row count (used to prove completeness)
3. Page through features:
   - resultOffset paging when the layer supports it
   - otherwise fetch all OBJECTIDs and request them in batches
4. Always ask the server for lon/lat (outSR=4326).
5. Use GeoJSON when the server offers it, else convert Esri JSON ourselves.
"""

from __future__ import annotations

import json
import logging
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import requests

log = logging.getLogger(__name__)

TIMEOUT = 120
RETRIES = 4


@dataclass
class LayerPull:
    name: str
    url: str
    metadata: dict[str, Any]
    server_count: int
    features: list[dict]
    pulled_at: str = field(default_factory=lambda: time.strftime("%Y-%m-%dT%H:%M:%S"))

    @property
    def complete(self) -> bool:
        return len(self.features) == self.server_count


class ArcGISClient:
    def __init__(self, session: requests.Session | None = None):
        self.session = session or requests.Session()

    def _get(self, url: str, **params: Any) -> dict[str, Any]:
        params.setdefault("f", "json")
        for attempt in range(1, RETRIES + 1):
            try:
                r = self.session.get(url, params=params, timeout=TIMEOUT)
                r.raise_for_status()
                data = r.json()
                if isinstance(data, dict) and "error" in data:
                    raise RuntimeError(f"ArcGIS error: {data['error']}")
                return data
            except (requests.RequestException, RuntimeError, ValueError) as exc:
                if attempt == RETRIES:
                    raise
                wait = 2**attempt
                log.warning("Request failed (%s), retry %d in %ss", exc, attempt, wait)
                time.sleep(wait)
        raise AssertionError("unreachable")

    def fetch(self, name: str, layer_url: str, where: str = "1=1") -> LayerPull:
        url = layer_url.rstrip("/")
        meta = self._get(url)
        total = int(self._get(f"{url}/query", where=where, returnCountOnly="true")["count"])
        page = int(meta.get("maxRecordCount") or 1000)
        oid = meta.get("objectIdField") or "OBJECTID"
        paging = bool((meta.get("advancedQueryCapabilities") or {}).get("supportsPagination"))
        geojson = "geojson" in (meta.get("supportedQueryFormats") or "").lower()
        log.info("%s: %d features on server, page %d, paging=%s, geojson=%s", name, total, page, paging, geojson)

        base = {"where": where, "outFields": "*", "outSR": 4326, "returnGeometry": "true"}
        features: list[dict] = []

        def run(params: dict) -> list[dict]:
            if geojson:
                return self._get(f"{url}/query", f="geojson", **params).get("features", [])
            return [esri_to_geojson(f) for f in self._get(f"{url}/query", **params).get("features", [])]

        if paging:
            offset = 0
            while offset < total:
                batch = run({**base, "orderByFields": oid, "resultOffset": offset, "resultRecordCount": page})
                if not batch:
                    break
                features.extend(batch)
                offset += len(batch)
                log.info("%s: %d / %d", name, len(features), total)
        else:
            ids = sorted(self._get(f"{url}/query", where=where, returnIdsOnly="true").get("objectIds") or [])
            for i in range(0, len(ids), page):
                features.extend(run({**base, "objectIds": ",".join(map(str, ids[i : i + page]))}))
                log.info("%s: %d / %d", name, len(features), total)

        pull = LayerPull(name, url, meta, total, features)
        if not pull.complete:
            log.error("%s: server has %d rows but we pulled %d", name, total, len(features))
        return pull


def esri_to_geojson(feat: dict) -> dict:
    """Minimal Esri JSON -> GeoJSON for points and polylines (all we need here)."""
    g = feat.get("geometry") or {}
    if "x" in g:
        geom = {"type": "Point", "coordinates": [g["x"], g["y"]]}
    elif "paths" in g:
        geom = {"type": "MultiLineString", "coordinates": g["paths"]}
    else:
        geom = None
    return {"type": "Feature", "properties": feat.get("attributes", {}), "geometry": geom}


def save_raw(pull: LayerPull, out_dir: Path) -> dict:
    """Write the pull exactly as received and return its manifest entry."""
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / f"{pull.name}.geojson").write_text(
        json.dumps({"type": "FeatureCollection", "features": pull.features})
    )
    (out_dir / f"{pull.name}.metadata.json").write_text(json.dumps(pull.metadata, indent=2))
    return {
        "layer": pull.name,
        "url": pull.url,
        "pulled_at": pull.pulled_at,
        "server_count": pull.server_count,
        "pulled_count": len(pull.features),
        "complete": pull.complete,
        "fields": [f["name"] for f in pull.metadata.get("fields", [])],
    }
