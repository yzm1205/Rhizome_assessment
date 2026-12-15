# VEC utility data pipeline

Extracts Vermont Electric Cooperative's (VEC) public ArcGIS layers, maps them to Rhizome's
domain model (Pole, Transformer, Span), and validates the result.

- **Stage 1, extraction:** all four layers pulled in full (server count = pulled count).
- **Stage 2, transformation:** every row kept; 99.9% of transformers and 98.5% of spans have a feeder id;
  82.9% of spans carry SAIDI / SAIFI / CAIDI.
- Stage 3 (design for 5, 10 or 100 customers) is in `docs/part3_design.md`.

## Setup and run

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"
pytest                                  # 8 tests, no network needed

python scripts/download_vec.py          # Stage 1: extract + profile
python -m rhizome.cli transform vec     # Stage 2: map to the schema
python -m rhizome.cli validate vec      # Stage 2: QA report -> data/reports/vec/qa_report.md
jupyter notebook notebooks/01_qa_report.ipynb   # charts and map for non-technical readers
```

## Layout

| Path                                    | Role                                                                                                         |
| --------------------------------------- | ------------------------------------------------------------------------------------------------------------ |
| `configs/vec/`                        | Everything VEC-specific: layer URLs, field mappings, code lists. A new customer = a new folder               |
| `src/rhizome/extract/arcgis.py`       | Generic ArcGIS REST puller: metadata, server count, paging, lon/lat output                                   |
| `src/rhizome/transform/transforms.py` | Small value transforms: units, years, kVA, placement codes                                                   |
| `src/rhizome/transform/spatial.py`    | Feeder assignment from the span network; neighbour fill for blank span ids                                   |
| `src/rhizome/transform/mapper.py`     | Applies the mapping, joins reliability, records what became NULL                                             |
| `src/rhizome/validate/checks.py`      | QA checks and the markdown report                                                                            |
| `scripts/`                            | `download_vec.py`, plus read-only investigations (`height_by_class.py`, `explore_reliability_gaps.py`) |
| `data/raw/vec/<date>/`                | Immutable pulls: GeoJSON + layer metadata + manifest                                                         |

---

## Stage 1: Extraction

### Sources

All under `https://services6.arcgis.com/xcyrEMQ4nxKC9P7Y/arcgis/rest/services/`.

| Layer                           | Service / layer                                                              | Rows   | Geometry |
| ------------------------------- | ---------------------------------------------------------------------------- | ------ | -------- |
| Poles                           | `VEC_Online_Viewer/FeatureServer/7`                                        | 57,892 | Point    |
| Spans-Distribution              | `VEC_Online_Viewer/FeatureServer/8`                                        | 55,526 | Line     |
| Transformers                    | `VEC_Online_Viewer/FeatureServer/3`                                        | 25,070 | Point    |
| Spans by FeederID (reliability) | `VEC_Reliability_Map_Five_Categories_w_Capital_Spend_WFL1/FeatureServer/0` | 2,632  | Line     |

The reliability layer was not linked from the item page. It was found in the reliability app's network
requests and the service's layer list.

### How

1. Read each layer's metadata (fields, coded values, subtypes, page size) and ask the server for its row count.
2. Download page by page in a fixed order, converted from Web Mercator (3857) to lon/lat (4326).
3. Save the pull untouched in `data/raw/vec/2026-12-14/`: one `.geojson`, one `.metadata.json` and a
   200-row sample CSV per layer, plus `manifest.json` (server count vs pulled count).
4. The raw folder is never edited, so the transformation can be re-run without hitting the server.

### What the data looks like

| Finding                | Detail                                                                                                                                   |
| ---------------------- | ---------------------------------------------------------------------------------------------------------------------------------------- |
| Feeder ids             | `gs_feeder_id` is a feeder **section**: `43-3N2` = substation 43, feeder 3, section N2. It is the key of the reliability layer |
| Poles                  | No feeder field at all; feeder must come from the spans each pole touches                                                                |
| Transformers           | Have `gs_substation` + `gs_feeder_number` (circuit level, e.g. `43-3`) but no section                                              |
| Span length            | `gs_line_defined_length` is in feet (matches geometry length). `Shape__Length` is Web Mercator units, about 1.4x ground distance     |
| Placement              | `SubtypePhase`: `1-x` overhead, `3-x` underground (x = phases)                                                                     |
| Reliability            | 2020 to 2024. SAIDI = `Total_Five_Year_Cust_Out / TotalMembers`: **customer-hours over five years**, not minutes per year        |
| Blank strings          | Many fields use `""` instead of NULL; counted as missing everywhere                                                                    |
| `gs_is_transmission` | 100% empty in the distribution layer                                                                                                     |

---

## Stage 2: Transformation

### Mapping

| Schema field  | Pole                                                                                                                            | Transformer                                                                      | Span                                                                                                                                                              |
| ------------- | ------------------------------------------------------------------------------------------------------------------------------- | -------------------------------------------------------------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `id`        | `gs_guid`                                                                                                                     | `OBJECTID` (no GUID on this layer)                                             | `gs_guid`                                                                                                                                                       |
| `feeder_id` | list of `gs_feeder_id` of spans within 3 m (fallback: nearest within 30 m)                                                    | `gs_feeder_id` of nearest span within 30 m (fallback: own substation + feeder) | `gs_feeder_id` (blank: filled from touching spans)                                                                                                              |
| Attributes    | `height_meters` = `gs_height` ft x 0.3048 · `age` = 2026 minus `gs_year_manufactured` · `load_class` = `gs_class` | `rated_kva` = `gs_rated_kva` as int                                          | `length_meters` = `gs_line_defined_length` ft x 0.3048 · `placement` from `SubtypePhase` · `saidi` / `saifi` / `caidi` joined on `gs_feeder_id` |
| Geometry      | Point, 4326                                                                                                                     | Point, 4326                                                                      | MultiLineString, 4326                                                                                                                                             |

Unmapped source fields are kept in `extra_attributes` (JSON). `feeder_id_source` records how each feeder id
was assigned.

### Run history

Each run fixed one issue the previous QA report exposed. **Bold** = changed from the previous run (all improvements).

| Check                                   | Run 1                    | Run 2           | Run 3           | Run 4          | Run 5            | Run 6                    |
| --------------------------------------- | ------------------------ | --------------- | --------------- | -------------- | ---------------- | ------------------------ |
| Pole `age` empty                      | 35.5%                    | **31.7%** | 31.7%           | 31.7%          | 31.7%            | 31.7%                    |
| Pole `age` unparseable to NULL        | 7,632                    | **5,436** | **5,430** | 5,430          | 5,430            | 5,430                    |
| Pole `height_meters` empty            | 8.7%                     | 8.7%            | 8.7%            | 8.7%           | 8.7%             | 8.7%                     |
| Pole `load_class` empty               | 12.7%                    | 12.7%           | 12.7%           | 12.7%          | 12.7%            | 12.7%                    |
| Pole `feeder_id` empty                | 7.5%                     | 7.5%            | 7.5%            | 7.5%           | 7.5%             | **7.2%**           |
| Span `feeder_id` empty                | 10.0%                    | 10.0%           | 10.0%           | 10.0%          | **1.5%**   | 1.5%                     |
| Span reliability (SAIDI) empty          | 24.3%                    | 24.3%           | 24.3%           | 24.3%          | **17.1%**  | 17.1%                    |
| Spans matched to reliability            | 42,025                   | 42,025          | 42,025          | 42,025         | **46,020** | 46,020                   |
| Transformer `feeder_id` empty         | 14.0%                    | 14.0%           | 14.0%           | **0.1%** | 0.1%             | **0.0%**           |
| Transformer circuit agrees with span    | 99.9%                    | 99.9%           | 99.9%           | 99.9%          | 99.9%            | **99.9% (24,511)** |
| Rows out (poles / spans / transformers) | 57,892 / 55,526 / 25,070 | same            | same            | same           | same             | same                     |

| Run | Change                                                                                                                                     |
| --- | ------------------------------------------------------------------------------------------------------------------------------------------ |
| 2   | Two-digit years (`78` = 1978, `01` = 2001) and estimates (`Est68`) read as years; the code had accepted only four digits             |
| 3   | Estimate typos `Es86`, `Et96` read as years                                                                                            |
| 4   | Transformers with no span within 30 m take their own substation + feeder (circuit level, e.g. `43-3`)                                    |
| 5   | Spans with a blank `gs_feeder_id` take the id of the spans they touch, only if all agree and it is on the same circuit (up to 10 rounds) |
| 6   | Poles and transformers match against the filled span ids from run 5                                                                        |

### Was any data lost?

- **Extraction: no.** Server count = pulled count for all four layers.
- **Transformation: no rows dropped.** 57,892 / 55,526 / 25,070 in and out. Unmapped columns are kept in `extra_attributes`.
- **Values that became NULL** are counted per field with examples in `data/reports/vec/transform_stats.json`:
  - Pole age: 5,430, of which 5,413 are `UNK` / `Unk` in VEC's own data; the rest are ambiguous (`4`, `156`, `198`, `1012`, `1076`).
  - Pole height: 12 (`0` x7, `>95` x5). The other missing heights are blank in the source.
  - Pole class: 198 `UNK`. Transformer kVA: 2 (`?`).
- **Precision:** `rated_kva` is an integer in the schema, so 37.5 and 112.5 kVA are rounded. A float would keep them.
- **Not linkable:** 843 spans (1.5%) still have no feeder id, and 9,506 spans (17.1%) have no reliability,
  mostly because their section is not in the reliability layer. 4,184 poles (7.2%) have no span within 30 m.

### Guesses and tradeoffs

| Decision                                                          | Why                                                                                                          |
| ----------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------ |
| Missing values stay NULL, never imputed into schema fields        | The brief asks for NULL where data is not provided; an invented height or year would look like a measurement |
| Two-digit years up to 26 read as 20xx, higher as 19xx             | Recovers 2,196 poles; a pole truly made in 1924 would be read as 2024                                        |
| Ambiguous years (`4`, `198`) and `>95` ft heights left NULL | Several readings are possible                                                                                |
| Pole `feeder_id` is a list                                      | Poles where two sections meet carry both (4,034 poles)                                                       |
| Spatial tolerances: 3 m touch, 30 m nearest, 1 m for span-to-span | Tight enough to stay on the network; results backed by the 99.9% circuit check                               |
| Circuit-level fallback for 451 transformers                       | Recorded by VEC, not guessed; marked in `feeder_id_source` because it is not a section                     |
| Neighbour fill skips spans touching two different sections        | Avoids guessing which section a span belongs to                                                              |
| SAIDI kept in VEC's units (5-year customer-hours)                 | Converting would hide how VEC defines it; units documented here                                              |
| `age` computed against 2026                                     | Reproducible; `install_year` would not go stale (see design doc)                                           |

Tested and **not applied**:

- **Height from class:** the most common height per class predicts hidden heights 70.2% exactly (baseline 55.9%,
  96.7% within one 5 ft step), but only 383 of 5,014 missing heights have a class to use. Not worth the risk.
- **`For GIS$` table (10,211 line sections):** no key format matched layer 0, so the values could not be proven
  to measure the same thing. Rejected.
- **Parent-section reliability** (use `43-3N` for a missing `43-3N2`): possible, but it is an area average, not
  the section's own number. Left for discussion.

### How it was validated

| Check                                                    | Result (run 6)                                                                             |
| -------------------------------------------------------- | ------------------------------------------------------------------------------------------ |
| Rows: server, pulled, output                             | Equal for all layers                                                                       |
| Duplicate ids                                            | 0                                                                                          |
| Geometry: empty, invalid, wrong type, outside VEC's area | 0 for all layers                                                                           |
| Span length: stated vs measured from geometry            | Median ratio 1.00; 13 spans off by more than 25%                                           |
| CAIDI = SAIDI / SAIFI                                    | Holds on every span with reliability                                                       |
| Reliability join                                         | 46,020 spans matched; no duplicate keys on the reliability side; 21 reliability ids unused |
| Transformer's own circuit vs the span it was matched to  | Agrees on 24,490 of 24,511 (99.9%), which also validates the neighbour fill                |
| Unit and pipeline tests                                  | 8 tests: every transform plus an end-to-end run on synthetic data                          |

The QA step also caught our own bug: run 1 showed pole age 35.5% empty because two-digit years were dropped.

Charts and a map of spans by SAIDI are in `notebooks/01_qa_report.ipynb`.

### Proposed schema changes (from VEC evidence)

Each change comes from a problem found in the VEC data; none needs new source data.

| Change                                                                                                                           | Applies to              | VEC evidence                                                                                                           |
| -------------------------------------------------------------------------------------------------------------------------------- | ----------------------- | ---------------------------------------------------------------------------------------------------------------------- |
| Add `customer_id`, `source_layer`, `source_id`, `extracted_at`, `schema_version`                                       | All tables              | Needed to run many customers in one warehouse and trace any row back to its source                                     |
| Add `feeder_id_source` (how the feeder was found)                                                                              | Pole, Transformer, Span | Feeders come from spatial join, nearest line, neighbour fill or own circuit; 451 transformers only reach circuit level |
| Model the feeder hierarchy: `substation_id`, `circuit_id`, `section_id`                                                    | Pole, Transformer, Span | `43-3N2` is a section of circuit `43-3`; transformers carry the circuit only                                       |
| Move reliability to its own table keyed by feeder section, with `period_start`, `period_end`, `unit`, `customers_served` | Span                    | SAIDI is customer-hours over 2020–2024, not minutes per year; 2,632 values were copied onto 55,526 spans              |
| `rated_kva` as float                                                                                                           | Transformer             | Real sizes 37.5 and 112.5 kVA are rounded by an int                                                                    |
| Add `is_estimate` flags (e.g. `age_is_estimate`)                                                                             | Pole                    | Many install years are marked `Est`; estimated and measured ages should not look the same                            |
| Add `voltage_class` (Primary / Secondary)                                                                                      | Span                    | Source subtypes split Primary and Secondary for both OH and UG; `placement` alone drops this                         |
| Keep `extra_attributes` (JSON of unmapped fields)                                                                              | All tables              | Lets us map more fields later without re-extracting; nothing is lost                                                   |

Pole `feeder_id` stays a list as in the brief: 4,034 poles touch more than one feeder.
