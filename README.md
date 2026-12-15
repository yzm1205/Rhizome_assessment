
# VEC utility data pipeline

This project pulls Vermont Electric Cooperative's (VEC) public ArcGIS data: poles, transformers, distribution
spans and feeder reliability. It maps them to Rhizome's schema (Pole, Transformer, Span) and checks the result
with a QA report. All customer-specific settings live in `configs/vec/`, so a new customer is a new config folder.

**Results:** all four layers pulled in full, no rows dropped. 99.9% of transformers and 98.5% of spans have a
feeder id. 82.9% of spans have SAIDI, SAIFI and CAIDI.

## How to run

Needs Python 3.11.

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"

pytest                                  # 8 tests, no network needed
python scripts/download_vec.py          # Stage 1: download raw data to data/raw/vec/<date>/
python -m rhizome.cli transform vec     # Stage 2: map to the schema -> data/processed/vec/*.parquet
python -m rhizome.cli validate vec      # Stage 2: QA report -> data/reports/vec/qa_report.md
jupyter notebook notebooks/01_qa_report.ipynb   # charts and a map
```

## Documents

| Document                                                                                      | What it covers                                                                                            |
| --------------------------------------------------------------------------------------------- | --------------------------------------------------------------------------------------------------------- |
| [docs/part1_part2_extraction_transformation.md](docs/part1_part2_extraction_transformation.md) | Parts 1 and 2: sources, extraction, data findings, mapping, run history, data loss, tradeoffs, validation |
| [docs/part3_design.md](docs/part3_design.md)                                                   | Part 3: scaling to 5, 10 and 100 customers, schema changes, AI and agent tooling                          |

## Layout

| Path             | Role                                            |
| ---------------- | ----------------------------------------------- |
| `configs/vec/` | VEC layer URLs and field mappings               |
| `src/rhizome/` | Generic code: extract, transform, validate, CLI |
| `scripts/`     | Download script and read-only investigations    |
| `notebooks/`   | QA charts and map                               |
| `tests/`       | Unit and end-to-end tests                       |
