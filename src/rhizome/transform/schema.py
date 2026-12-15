"""Target domain model (Rhizome's simplified schema), expressed as plain data
so the mapper, the validator and the docs all read from one place."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Column:
    name: str
    dtype: str  # "str" | "float" | "int" | "list[str]"
    allowed: tuple[str, ...] | None = None
    min: float | None = None
    max: float | None = None


@dataclass(frozen=True)
class AssetSchema:
    name: str
    geometry_type: str  # shapely geom_type expected in output
    columns: tuple[Column, ...]

    @property
    def column_names(self) -> list[str]:
        return ["id"] + [c.name for c in self.columns]


POLE = AssetSchema(
    "Pole",
    "Point",
    (
        # Deviation from the brief: a list, because a pole can carry spans of several feeders.
        Column("feeder_id", "list[str]"),
        Column("height_meters", "float", min=4, max=40),
        Column("age", "float", min=0, max=126),
        Column("load_class", "str"),
    ),
)

TRANSFORMER = AssetSchema(
    "Transformer",
    "Point",
    (
        Column("feeder_id", "str"),
        Column("rated_kva", "int", min=1, max=10000),
    ),
)

SPAN = AssetSchema(
    "Span",
    "MultiLineString",
    (
        Column("length_meters", "float", min=0.3, max=3000),
        Column("feeder_id", "str"),
        Column("saidi", "float", min=0),
        Column("saifi", "float", min=0),
        Column("caidi", "float", min=0),
        Column("placement", "str", allowed=("Overhead", "Underground")),
    ),
)

SCHEMAS = {s.name: s for s in (POLE, TRANSFORMER, SPAN)}
