"""Small, pure, unit-testable value transforms.

Each is referenced by name in configs/<customer>/mappings.yaml. Customer-specific
details (null codes, prefix codes) are passed in as `args` from the YAML, so the
functions themselves stay generic.
"""

from __future__ import annotations

import re
from typing import Any, Callable

import pandas as pd
from shapely.geometry import LineString, MultiLineString
from shapely.geometry.base import BaseGeometry

FT_TO_M = 0.3048
REFERENCE_YEAR = 2026  # fixed so `age` is reproducible; see README (install_year is the better field)

_NUM = re.compile(r"-?\d+(\.\d+)?")
_AMBIGUOUS = re.compile(r"[<>]|greater|less|unk", re.IGNORECASE)


def is_null(v: Any) -> bool:
    if v is None:
        return True
    if isinstance(v, float) and pd.isna(v):
        return True
    if isinstance(v, str) and not v.strip():
        return True
    return v is pd.NA


def identity(v, **_):
    return None if is_null(v) else v


def to_str(v, null_values: list[str] | None = None, **_):
    """String, with customer-specific 'unknown' codes turned into NULL."""
    if is_null(v):
        return None
    s = str(v).strip()
    if null_values and s.upper() in {n.upper() for n in null_values}:
        return None
    return s


def to_float(v, **_):
    """Lenient number parse ('40', "40'", '37.5 KVA'), strict on ambiguous text ('>95', 'UNK')."""
    if is_null(v):
        return None
    if isinstance(v, (int, float)):
        return float(v)
    s = str(v)
    if _AMBIGUOUS.search(s):
        return None
    m = _NUM.search(s)
    return float(m.group()) if m else None


def to_int(v, **_):
    f = to_float(v)
    return None if f is None else int(round(f))


def feet_to_meters(v, min_ft: float = 0.0, **_):
    """Feet to metres. Values <= min_ft (e.g. 0 used as a placeholder) become NULL."""
    f = to_float(v)
    if f is None or f <= min_ft:
        return None
    return round(f * FT_TO_M, 3)


def kva(v, **_):
    """'25' -> 25, '37.5' -> 38, '3x25' (bank) -> 75. Schema wants int; rounding is reported in QA."""
    if is_null(v):
        return None
    s = str(v).upper()
    bank = re.match(r"\s*(\d+)\s*[X*]\s*(\d+(\.\d+)?)", s)
    if bank:
        return int(round(int(bank.group(1)) * float(bank.group(2))))
    f = to_float(s)
    return None if f is None or f <= 0 else int(round(f))


# def age_from_year(v, min_year: int = 1900, ref_year: int = REFERENCE_YEAR, **_):
#     """Year string -> age in years. Implausible years (0, 2121) become NULL."""
#     f = to_float(v)
#     if f is None:
#         return None
#     year = int(f)
#     if year < min_year or year > ref_year:
#         return None
#     return float(ref_year - year)

def age_from_year(v, min_year: int = 1900, ref_year: int = REFERENCE_YEAR, **_):
    """Year text -> age in years.

    Accepts '1996', two-digit years ('78' -> 1978, '01' -> 2001) and estimates
    ('Est68' -> 1968). 'UNK', 0 and implausible years (2121) become NULL.
    """
    if is_null(v):
        return None
    s = str(v).strip().upper()
    # if s.startswith("EST"):
    #     s = s[3:].strip()
    s = re.sub(r"^(EST|ES|ET)\s*", "", s)  # estimate markers, incl. typos
    m = re.fullmatch(r"(\d{2}|\d{4})(\.0+)?", s)
    if not m:
        return None
    year = int(m.group(1))
    if len(m.group(1)) == 2:
        year += 2000 if year <= ref_year % 100 else 1900
    if year < min_year or year > ref_year:
        return None
    return float(ref_year - year)


def placement(v, prefix_map: dict[str, str] | None = None, **_):
    """Overhead / Underground. `prefix_map` lets a customer map codes like '1-1' -> Overhead."""
    if is_null(v):
        return None
    s = str(v).strip()
    for prefix, value in (prefix_map or {}).items():
        if s.startswith(prefix):
            return value
    u = s.upper()
    if u in {"OH", "O"} or u.startswith("OH") or "OVERHEAD" in u:
        return "Overhead"
    if u in {"UG", "U"} or u.startswith("UG") or "UNDERGROUND" in u:
        return "Underground"
    return None


def to_multilinestring(g: BaseGeometry | None):
    if g is None or g.is_empty:
        return None
    if isinstance(g, LineString):
        return MultiLineString([g])
    if isinstance(g, MultiLineString):
        return g
    return None


def circuit_id(substation: Any, feeder_number: Any) -> str | None:
    """'6', '2' -> '06-2'. Matches the zero-padded prefix of VEC's gs_feeder_id."""
    if is_null(substation) or is_null(feeder_number):
        return None
    sub = str(substation).strip()
    sub = f"{int(sub):02d}" if sub.isdigit() else sub
    return f"{sub}-{str(feeder_number).strip()}"


TRANSFORMS: dict[str, Callable] = {
    "identity": identity,
    "str": to_str,
    "float": to_float,
    "int": to_int,
    "feet_to_meters": feet_to_meters,
    "kva": kva,
    "age_from_year": age_from_year,
    "placement": placement,
}
