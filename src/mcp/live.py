"""The live quote: the frozen v1 model's predict_proba, run for each request. Served at GET /v2/quote-live.

A request names a hub, an airline (or none) and the scheduled connection time. The model needs more than that per
connection (outbound hour, weekday, inbound arrival hour, inbound route history), so the request is priced over the
cell's reference connections (serving/v1_reference.npz, built by scripts/build_reference.py): real development
connections from the same hub, airline and 15-minute bucket the price table uses. Each one is given the requested
connection time and scored by the model, and the price is the mean of the per-connection prices:

    p        = isotonic(gbm.predict_proba(features))           per reference connection
    price    = max(p, floor) x (rebooking + overnight cost x overnight) / target loss ratio
    quote    = means over the reference connections, then the table's offer / do-not-offer thresholds

With `own_minutes=True` every reference connection keeps its own scheduled time. That is the table's cell mean, and
tests/test_live.py checks it agrees with site/prices.js within stated tolerances for every cell.

The v1 model has no month feature, so a quote does not depend on the month. Costs, the loss ratio, the price cap and
the probability floor are read from the price table's own payload, so the two quotes cannot use different assumptions.
"""
from __future__ import annotations

import json
import warnings
from pathlib import Path

import joblib
import numpy as np

from mcp.service import MAX_SLACK, MIN_SLACK, NEXT_FLIGHT, OFFER_AT, REFUSE_AT, PriceService, QuoteError, sha256

ROOT = Path(__file__).resolve().parents[2]
MODEL = ROOT / "models" / "pmiss.joblib"
REFERENCE = ROOT / "serving" / "v1_reference.npz"
MODEL_VERSION = ROOT / "serving" / "model_version.json"     # written by the release workflow from the registry
REGISTRY_NAME = "missed_connection_pmiss"

CAVEATS = (
    "The price is the mean over real development connections in this hub, airline and time bucket, each scored "
    "by the model at the requested connection time. It is not a quote for one named itinerary.",
    "The v1 model has no month or season term. Its level was calibrated on spring 2025.",
    "Connections are synthetic same-airline pairings, weighted by real route traffic. They are not observed itineraries.",
    "Costs, the target loss ratio and the price cap are assumptions, not company data.",
    "Demand is untested: an airline usually rebooks a missed connection on one ticket for free.",
)


def model_version(path: Path = MODEL_VERSION) -> dict:
    """Registry name, version and alias of the served model, if the image was built by the release workflow."""
    if path.exists():
        return json.loads(path.read_text(encoding="utf-8"))
    return {"registry_name": None, "version": None, "alias": None, "source": "repository file, not from the registry"}


class LiveQuoteService:
    def __init__(self, table: PriceService, model_path: Path = MODEL, reference_path: Path = REFERENCE):
        self.table = table
        self.bundle = joblib.load(model_path)
        ref = np.load(reference_path)
        if list(ref["features"]) != list(self.bundle["features"]):
            raise ValueError("the reference file was built for another feature list")
        self.X, self.overnight, self.fare, self.k = ref["X"], ref["overnight"].astype(float), ref["fare"], int(ref["k"])
        self._slack_col = list(ref["features"]).index("slack_min")
        self._cells = {(h, c, int(s)): int(i) for h, c, s, i in
                       zip(ref["cell_hub"], ref["cell_carrier"], ref["cell_slack"], ref["cell_start"])}
        version = model_version()
        self.model_info = {**version, "registry_name": version["registry_name"] or REGISTRY_NAME,
                           "artifact_sha256": sha256(model_path), "reference_sha256": sha256(reference_path),
                           "reference_connections_per_cell": self.k}

    def predict(self, X: np.ndarray) -> np.ndarray:
        """Calibrated P(miss). Same arithmetic as mcp.pricing.score, on the encoded numpy matrix."""
        with warnings.catch_warnings():
            # the model was fitted on a DataFrame; the matrix has the same columns in the same order
            warnings.filterwarnings("ignore", message="X does not have valid feature names")
            raw = self.bundle["gbm"].predict_proba(X)[:, 1]
        return self.bundle["isotonic"].predict(raw)

    def quote(self, hub: str, minutes: int, airline: str | None = None, next_flight: str = "typical",
              own_minutes: bool = False) -> dict:
        if hub not in self.table.hubs:
            raise QuoteError(f"unknown hub {hub!r}; available: {', '.join(self.table.hubs)}")
        if next_flight not in NEXT_FLIGHT:
            raise QuoteError(f"next_flight must be one of {', '.join(NEXT_FLIGHT)}")
        carrier = (airline or "ALL").upper()
        if carrier != "ALL" and carrier not in self.table.carriers.get(hub, []):
            raise QuoteError(f"airline {carrier!r} is not listed at {hub}; "
                             f"available: {', '.join(self.table.carriers.get(hub, []))}")
        b = PriceService.bucket(minutes)
        start = self._cells.get((hub, carrier, b))
        fallback = start is None
        if fallback:
            start = self._cells[(hub, "ALL", b)]
        rows = slice(start, start + self.k)
        X = self.X[rows].copy()
        if not own_minutes:
            X[:, self._slack_col] = minutes
        p = self.predict(X)

        A = self.table.assumptions
        overnight = {"typical": self.overnight[rows], "same": 0.0, "next": 1.0}[next_flight]
        prices = np.maximum(p, A["min_p_miss"]) * (A["rebooking_cost"] + A["overnight_cost"] * overnight) / A["target_loss_ratio"]
        fare = self.fare[rows]
        price, share = float(prices.mean()), float((prices <= A["wtp_cap_pct"] * fare).mean())
        decision = "offer" if share >= OFFER_AT else "do_not_offer" if share <= REFUSE_AT else "offer_selectively"
        return {
            "hub": hub, "airline": "ALL" if fallback else carrier, "connection_minutes": minutes,
            "bucket": f"{b}-{b + 14}" if b < 210 else "210-225", "next_flight": next_flight,
            "p_miss": round(float(p.mean()), 5), "expected_claim_cost": round(price * A["target_loss_ratio"], 2),
            "price": round(price, 2), "average_fare": round(float(fare.mean()), 2),
            "price_share_of_fare": round(price / float(fare.mean()), 4),
            "share_within_price_cap": round(share, 4), "decision": decision,
            "used_all_airlines_fallback": fallback and carrier != "ALL",
            "reference_connections": self.k,
            "model": self.model_info,
            "assumptions": {k: A[k] for k in ("rebooking_cost", "overnight_cost", "target_loss_ratio", "wtp_cap_pct", "min_p_miss")},
            "caveats": list(CAVEATS),
        }
