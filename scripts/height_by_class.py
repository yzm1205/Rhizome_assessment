"""Can pole class predict a missing pole height? A read-only check, no model.

Rule: for each load_class, take the most common height among poles whose height
is known. Test it on 20% of known poles that we hide, then report how many
missing heights it could fill. Nothing is written to the pipeline outputs.

Usage (from the project root):  python scripts/height_by_class.py
"""

from pathlib import Path

import geopandas as gpd
import pandas as pd

POLES = Path("data/processed/vec/Pole.parquet")
FIVE_FT = 1.524  # one height step on VEC's coded list, in metres

df = gpd.read_parquet(POLES)[["load_class", "height_meters"]]
known = df[df["height_meters"].notna() & df["load_class"].notna()]

# 1. Hide 20% of the known heights to test the rule honestly.
test = known.sample(frac=0.2, random_state=42)
train = known.drop(test.index)

# 2. The rule: most common height per class, learned on the other 80%.
lookup = train.groupby("load_class")["height_meters"].agg(lambda s: s.mode().iloc[0])
guess = test["load_class"].map(lookup)

ok = guess.notna()
exact = (guess[ok] == test.loc[ok, "height_meters"]).mean()
within_5ft = ((guess[ok] - test.loc[ok, "height_meters"]).abs() <= FIVE_FT + 1e-6).mean()
baseline = (test["height_meters"] == train["height_meters"].mode().iloc[0]).mean()

print("Most common height per class (feet):")
print((lookup / 0.3048).round().astype(int).sort_index().to_string())
print(f"\nTest poles: {len(test):,}")
print(f"Exact match:         {exact:.1%}")
print(f"Within one step (5 ft): {within_5ft:.1%}")
print(f"Baseline, always guess the overall most common height: {baseline:.1%}")

# 3. How many missing heights could this fill?
missing = df[df["height_meters"].isna()]
fillable = missing["load_class"].isin(lookup.index)
print(f"\nPoles missing height: {len(missing):,}")
print(f"  have a class the rule knows: {fillable.sum():,} ({fillable.mean():.1%})")
print(f"  also missing class (cannot fill): {(~fillable).sum():,}")