import json
import re
from collections import Counter
from pathlib import Path

import pandas as pd

WATER_TERMS = re.compile(r"water|well|pump|drill|irrigat", re.I)


def profile_tdlr(path: Path) -> None:
    payload = json.loads(Path(path).read_text(encoding="utf-8"))
    records = payload.get("records", payload)
    df = pd.DataFrame(records)

    print("\\n=== SNAPSHOT ===")
    print(json.dumps(payload.get("_metadata", {}), indent=2))
    print(f"Rows: {len(df):,} | Columns: {len(df.columns):,}")

    if df.empty:
        print("No records returned.")
        return

    print("\\n=== COLUMNS ===")
    for col in df.columns:
        missing = df[col].isna().mean() * 100
        print(f"{col:35} missing={missing:6.2f}%  unique={df[col].nunique(dropna=True):,}")

    print("\\n=== LIKELY LICENSE / PROGRAM FIELDS ===")
    candidates = [c for c in df.columns if any(x in c.lower() for x in ("license", "type", "program", "category", "profession"))]
    for col in candidates:
        print(f"\\n{col}")
        values = df[col].fillna("").astype(str)
        counts = values.value_counts().head(30)
        print(counts.to_string())

    print("\\n=== WATER-RELATED RECORDS (TEXT HEURISTIC) ===")
    text_cols = [c for c in df.columns if df[c].dtype == "object"]
    mask = pd.Series(False, index=df.index)
    for col in text_cols:
        mask |= df[col].fillna("").astype(str).str.contains(WATER_TERMS)
    water = df[mask]
    print(f"Potential water-related rows: {len(water):,} / {len(df):,}")
    if not water.empty:
        for col in candidates:
            if col in water:
                print(f"\\nTop values in {col}:")
                print(water[col].fillna("").astype(str).value_counts().head(30).to_string())
