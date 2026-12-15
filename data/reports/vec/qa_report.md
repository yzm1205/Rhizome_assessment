# QA report

## Pole

- Rows: server 57892, pulled 57892, output 57892
- Duplicate ids: 0
- Empty values per field:
  - feeder_id: 7.2%
  - height_meters: 8.7%
  - age: 31.7%
  - load_class: 12.7%
- Geometry: {'null_or_empty': 0, 'invalid': 0, 'wrong_type': 0, 'outside_service_bbox': 0}
- Feeder checks:
  - feeder_source: {'span_within_3m': 49936, 'none': 4184, 'nearest_span_within_30m': 3772}
  - assets_on_more_than_one_feeder: 4034
- Values present in source but unparseable (set to NULL):
  - height_meters (gs_height): 12  e.g. {'0': 7, '>95': 5}
  - age (gs_year_manufactured): 5430  e.g. {'UNK': 2958, 'Unk': 2455, '4': 3, '156': 2, '198': 1, 'Unkno': 1, '1012': 1, '1076': 1}
  - load_class (gs_class): 198  e.g. {'UNK': 198}

## Span

- Rows: server 55526, pulled 55526, output 55526
- Duplicate ids: 0
- Empty values per field:
  - length_meters: 0.0%
  - feeder_id: 1.5%
  - saidi: 17.1%
  - saifi: 17.1%
  - caidi: 17.1%
  - placement: 0.0%
- Values outside expected range: {'length_meters': 1}
- Geometry: {'null_or_empty': 0, 'invalid': 0, 'wrong_type': 0, 'outside_service_bbox': 0}
- Span checks:
  - length_stated_vs_geometry_median_ratio: 1.0
  - length_off_by_more_than_25pct: 13
  - caidi_not_equal_saidi_over_saifi_1pct: 0
  - spans_with_reliability: 46020
  - spans_without_reliability: 9506
  - distinct_feeders: 4288
  - overhead_km: 3927.3
  - underground_km: 615.9
- Feeder checks:
  - feeder_source: {'source': 49951, 'neighbour_fill_round_1': 2142, 'neighbour_fill_round_2': 1099, 'none': 843, 'neighbour_fill_round_3': 557, 'neighbour_fill_round_4': 313, 'neighbour_fill_round_5': 211, 'neighbour_fill_round_6': 142, 'neighbour_fill_round_7': 107, 'neighbour_fill_round_8': 73, 'neighbour_fill_round_9': 50, 'neighbour_fill_round_10': 38}
- join_rows_with_key: 54683
- join_rows_matched: 46020
- join_right_duplicate_keys: 0
- join_right_keys_unused: 21

## Transformer

- Rows: server 25070, pulled 25070, output 25070
- Duplicate ids: 0
- Empty values per field:
  - feeder_id: 0.0%
  - rated_kva: 0.8%
- Geometry: {'null_or_empty': 0, 'invalid': 0, 'wrong_type': 0, 'outside_service_bbox': 0}
- Feeder checks:
  - feeder_source: {'nearest_span_within_30m': 24613, 'own_substation_feeder (circuit level)': 451, 'none': 6}
  - circuit_attribute_agrees_with_span: 24490/24511 (99.9%)
- Values present in source but unparseable (set to NULL):
  - rated_kva (gs_rated_kva): 2  e.g. {'?': 2}
