"""Build the reference connections the live endpoint scores (serving/v1_reference.npz). Run once, by hand, with the data.

    cd src && python ../scripts/build_reference.py

Why it exists: the price table (site/prices.js) is a passenger-weighted mean over thousands of development connections
per cell (hub x airline or all airlines x 15-minute bucket). A request names only the hub, the airline and the
connection time. The model also needs the hour of the outbound flight, the weekday, the inbound arrival hour and the
inbound route's history, which differ from one connection to the next. So the live endpoint scores a fixed sample of
real connections from the cell and averages, exactly as the table does, but with predict_proba run per request.

The sample: K connections per cell from data/parquet/features/PRICING_TRAIN.parquet (TRAIN window, 2024-01 to 2025-06,
the same rows the table was built from, no sealed month). They are drawn by systematic sampling with probability
proportional to passenger weight, after sorting by (overnight, price). Sorting first spreads the draws over the whole
range of risk, so the sample mean lands close to the cell mean. Each drawn connection then counts once.

The file holds model features and the two pricing inputs (overnight, fare) only. No identifiers, no outcomes.
"""
from __future__ import annotations

import sys
from pathlib import Path

import joblib
import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from mcp.features import OUT  # noqa: E402
from mcp.model import bucket_of  # noqa: E402
from mcp.pricing import MODEL, load_config, load_guards, price, score  # noqa: E402
from mcp.service import load_payload  # noqa: E402

REFERENCE = ROOT / "serving" / "v1_reference.npz"
K = 400


def systematic_pps(frame: pd.DataFrame, k: int) -> pd.DataFrame:
    """k rows, probability proportional to weight, systematic over the frame sorted by (overnight, price)."""
    s = frame.sort_values(["overnight", "price"], kind="mergesort")
    cum = np.cumsum(s["weight"].to_numpy()) / s["weight"].sum()
    return s.iloc[np.searchsorted(cum, (np.arange(k) + 0.5) / k)]


def main() -> None:
    bundle, cfg, guards = joblib.load(MODEL), load_config(), load_guards()
    use = bundle["features"]
    df = pd.read_parquet(OUT / "PRICING_TRAIN.parquet", columns=use + ["overnight", "fare", "weight"])
    df["p"] = score(df, bundle)
    df["price"] = price(df["p"], df["overnight"], cfg, guards)
    df["bucket"] = bucket_of(df["slack_min"])

    keys = [(c["hub"], c["carrier"], c["slack"]) for c in load_payload()["cells"]]
    parts, starts = [], [0]
    for hub, carrier, slack in keys:
        cell = df[(df["hub"] == hub) & (df["bucket"] == (slack - 45) // 15) & ((df["carrier"] == carrier) | (carrier == "ALL"))]
        parts.append(systematic_pps(cell, K))
        starts.append(starts[-1] + K)
    ref = pd.concat(parts, ignore_index=True)
    codes = {c: {lvl: i for i, lvl in enumerate(levels)} for c, levels in bundle["cats"].items()}
    X = np.column_stack([ref[c].map(codes[c]).to_numpy(float) if c in codes else ref[c].to_numpy(float) for c in use])

    REFERENCE.parent.mkdir(exist_ok=True)
    np.savez_compressed(REFERENCE, features=np.array(use), X=X, overnight=ref["overnight"].to_numpy(np.int8),
                        fare=ref["fare"].to_numpy(float), cell_hub=np.array([k[0] for k in keys]),
                        cell_carrier=np.array([k[1] for k in keys]), cell_slack=np.array([k[2] for k in keys]),
                        cell_start=np.array(starts[:-1]), k=np.array(K))
    print(f"{len(keys)} cells x {K} connections -> {REFERENCE.relative_to(ROOT)} ({REFERENCE.stat().st_size / 1e6:.1f} MB)")


if __name__ == "__main__":
    main()
