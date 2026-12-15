
# CLAUDE.md: context for Claude Code

## The task

Take-home for Rhizome (utility data company), about 5 hours. Client: Vermont Electric Cooperative (VEC).

1. **Extraction**: pull Poles, Spans - Distribution, Transformers and the Spans-by-FeederID reliability data;
   scripts plus a description, summary stats and visuals.
2. **Transformation**: map to the schema below (NULL where missing) and answer: was data lost? what guesses
   or tradeoffs? how was it validated?
3. **Design**: 1-2 pages (`docs/part3_design.md`) on scaling to 5, 10 or 100 customers, schema changes, and AI/agent
   tooling for internal and external stakeholders.

They assess: handling messy data, fast QA that non-technical people can read, a repeatable and scalable
design, thoughtful use of AI. The candidate must explain every line, so keep code simple and readable.

## Target schema

```
Pole:        id, feeder_id (list[str]), height_meters, age, load_class, geometry POINT 4326
Transformer: id, feeder_id, rated_kva (int), geometry POINT 4326
Span:        id, length_meters, feeder_id, saidi, saifi, caidi, placement (Overhead|Underground),
             geometry MULTILINESTRING 4326
```

Extra columns we add: `extra_attributes` (JSON of unmapped source fields), `source_layer`,
`feeder_id_source`, and for transformers `circuit_attr` and `circuit_match`.

## Current state (all built, 8 tests passing on synthetic data)

- Sources and full URLs: `configs/vec/sources.yaml`. Mappings with real field names: `configs/vec/mappings.yaml`.
- `python scripts/download_vec.py` extracts all four layers to `data/raw/vec/<date>/` and prints a profile.
- `python -m rhizome.cli transform vec` then `validate vec`. Reports go to `data/reports/vec/`.
- `notebooks/01_qa_report.ipynb` builds the stakeholder view (charts, worst feeders, folium map).

## What we learned from the real data (first pull, 2026-12-14)

- Counts: poles 57,892; transformers 25,070; spans 55,526; reliability 2,632. All pulls complete.
- `gs_feeder_id` (e.g. `43-3N2`) = feeder section; same format as the reliability layer's key. ~10% of spans have none.
- Poles have no feeder field -> spatial assignment from spans (3 m, fallback 30 m nearest).
- Transformers: own `gs_substation` + `gs_feeder_number` is circuit level; feeder section comes from the nearest span.
  `gs_substation` is not zero-padded ('6') while `gs_feeder_id` is ('06-2E4A'); `circuit_id()` pads it.
- SAIDI = Total_Five_Year_Cust_Out / TotalMembers: customer-hours over 2020-2024 (not minutes/year).
- `gs_line_defined_length` is feet. `Shape__Length` is Web Mercator units (ignore except for QA).
- `SubtypePhase`: `1-*` Overhead, `3-*` Underground (one odd `3-0`, 14 blank).
- `gs_is_transmission` is 100% empty in the distribution layer.
- Blank strings are common; `load_raw` turns them into NULL.
- Pole height: coded feet; `>95` and `0` -> NULL. Year: 0 and 2121 present -> NULL outside 1900-2026.
- kVA: text; 37.5 / 112.5 get rounded (schema says int); `99` (57 rows) looks like a placeholder, flag it.
- Reliability service also has table 8 ('For GIS$', 10,211 line sections, finer than gs_feeder_id). Out of scope.

## Rules

- Customer-specific details go in `configs/`, never in `src/`.
- Never edit `data/raw/`. It is the record of what the server returned.
- Run `pytest` after every change; add a test for each new transform.
- Prefer showing numbers from the real run over claims.

## Next tasks, in order

1. Run on real data: `python scripts/download_vec.py`, then `python -m rhizome.cli transform vec`, `validate vec`.
   Watch run time of the spatial joins (57k poles x 55k spans); report it.
2. Read `qa_report.md` and `transform_stats.json`; investigate every non-zero problem count.
   Tune tolerances only with evidence (e.g. distance histogram of nearest span).
3. Add to QA: count of kVA = 99, and count of rounded kVA values.
4. Execute the notebook; save `data/reports/vec/qa_map.html`.
5. Fill the Part 2 answers in docs/part1_part2_extraction_transformation.md with the real numbers.
6. Design doc lives in `docs/part3_design.md`.
