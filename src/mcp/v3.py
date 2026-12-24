"""v3: overnight gap cover on marketing-network connections, with sourced costs. Run with MCP_VARIANT=v3.

What changed from v1/v2, and why (docs/archive/decisions.md, VALIDATION.md Part 5):
  population  connections within the same MARKETING network (how tickets are sold), not the reporting airline
  product     PARAMETRIC OVERNIGHT GAP COVER: pays the GSA hotel + meals rate for the hub and month when a connection
              is missed, the next flight to the destination is the next day, and BTS does NOT code the inbound
              problem to the airline. Airlines already cover hotels for disruptions they cause (DOT dashboard), so
              this pays only in the gap, and every condition can be checked from public data.
  label       y_gap = missed AND inbound cause is not 'carrier' (strict, checkable reading)
  cost        GSA lodging (hub ZIP, month) + M&IE, instead of an invented $180
  selection   the v2 rule (pooled log loss, ties to the simpler policy), candidates incl. per-hub calibration,
              evaluated walk-forward WITH a one-month booking lag, because that is how it would run

    MCP_VARIANT=v3 python -m mcp.v3 select      walk-forward selection on Oct 2025 to Aug 2026 (development data)
    MCP_VARIANT=v3 python -m mcp.v3 fit         final GBMs (gap and any-miss) on Jan 2024 to Feb 2026, calibration
                                                statistics on Mar to Aug 2026, saved for the pre-registered test
"""
from __future__ import annotations

import json
import sys

import duckdb
import joblib
import numpy as np
import pandas as pd

from mcp import features as F
from mcp.calibration import known_months, make_calibrator, month_stats
from mcp.causes import inbound_cause_sql
from mcp.connections import ROOT, WEIGHTED
from mcp.costs import RESULTS as GSA_RESULTS
from mcp.costs import overnight_cost
from mcp.model import EPS, fit_gbm
from mcp.pricing import SEVERITY
from mcp.split import where
from mcp.v2 import CANDIDATES, FEATURE_SETS, LEAVES, SIMPLICITY, TOLERANCE
from mcp.variant import MARKETING

SEVERITY_FULL = SEVERITY.with_name("severity_full_v3.parquet")
# Development files. From September 2026 on, files in year=2026 belong to the pre-registered NEXT window: they are
# excluded not by this glob but by every predicate used with it (V3_SFIT and V3_FIT end before March 2026, and scored
# months are named explicitly up to August 2026). tests/test_v3.py checks the module never names the NEXT window.
DEV_GLOB = (WEIGHTED / "mct=45" / "year=202[456]" / "*.parquet").as_posix()
SELECTION = ROOT / "results" / "v3_selection.json"
DEV_RESULTS = ROOT / "results" / "v3_dev.json"
BUNDLE = ROOT / "models" / "pmiss_v3.joblib"
STATE = ROOT / "models" / "v3_state.json"
LAG = 1                          # booking lead: month m is priced from months up to m-2
SEL_ROWS, EVAL_FRAC = 5_000_000, 0.10
FIRST_OOS = "2025-07"            # first month after V3_SFIT: calibrators may use months from here on
TARGET_LR = 0.65
# Price cap as a share of the fare. Comprehensive travel insurance costs about 4 to 10% of trip cost (Squaremouth,
# about 6% on recent sales); a single-risk add-on should sit below that, so 5%, tested at 3% and 7% (VALIDATION.md 5).
WTP_CAP, WTP_CAPS = 0.05, (0.03, 0.05, 0.07)


TRAINED_MCT = 45                 # the minimum connection time the frozen model was built and labelled with
VALIDATED_MCT = (35, 60)         # the range over which the re-expression below was checked (VALIDATION.md 5G)


def model_slack(slack_min, mct: float = TRAINED_MCT) -> np.ndarray:
    """What the frozen model should be told the scheduled gap is, for an airline whose minimum connection time is `mct`.

    A connection is missed when the passenger has less than the minimum between the real arrival and the real departure,
    so the risk depends on the buffer above the minimum, (scheduled gap - minimum), not on the scheduled gap alone. The
    model was built with a 45-minute minimum; a 70-minute gap at a 60-minute airport is a 10-minute buffer, which the
    model knows as a 55-minute gap. Nothing is retrained."""
    return np.asarray(slack_min, float) - (mct - TRAINED_MCT)


def price(p, cost) -> np.ndarray:
    """Premium = expected payout / target loss ratio."""
    return np.asarray(p, float) * np.asarray(cost, float) / TARGET_LR


def gsa_table() -> dict:
    raw = json.loads(GSA_RESULTS.read_text())["rates"]
    return {h: {int(fy): {**p, "lodging": {int(m): v for m, v in p["lodging"].items()}} for fy, p in v.items()} for h, v in raw.items()}


def claim_cost(df: pd.DataFrame, table: dict) -> np.ndarray:
    """The gap cover's payout if a claim is triggered: GSA lodging + M&IE for the hub and month, only for connections
    whose next flight is the next day (no overnight, no payout)."""
    ym = df["out_sched_dep"]
    cost = np.array([overnight_cost(table, h, y, m) for h, y, m in zip(df["hub"], ym.dt.year, ym.dt.month)])
    return cost * df["overnight"].to_numpy()


def gap_label_sql(feature_query: str, flights: str | None = None) -> str:
    """Add the inbound cause and the gap label to any feature query that carries the connection keys:
    y_gap = 1 when the connection was missed AND BTS does not code the inbound problem to the airline."""
    ic = inbound_cause_sql(flights) if flights else inbound_cause_sql()
    return f"""
    WITH f AS ({feature_query}), ic AS ({ic})
    SELECT f.*, COALESCE(ic.cause, 'unattributed') AS cause,
           (f.y = 1 AND COALESCE(ic.cause, 'unattributed') <> 'carrier')::INT AS y_gap
    FROM f LEFT JOIN ic ON ic.carrier = f.carrier AND ic.flight_date = f.in_flight_date AND ic.flight_number = f.in_flight_number
                       AND ic.crs_dep_hhmm = f.in_crs_dep_hhmm AND ic.origin = f.origin AND ic.dest = f.hub"""


def frame_sql(source: str, predicate: str, frac: float) -> str:
    """Booking-time features + the gap label + severity for connections in `source`."""
    return gap_label_sql(F.feature_sql(source, predicate, frac, SEVERITY_FULL.as_posix(), with_keys=True))


def month_file(y: int, m: int) -> str:
    return (WEIGHTED / "mct=45" / f"year={y}" / f"month={m:02d}.parquet").as_posix()


def month_predicate(y: int, m: int) -> str:
    ny, nm = (y + 1, 1) if m == 12 else (y, m + 1)
    return f"(r.out_sched_dep >= TIMESTAMP '{y}-{m:02d}-01' AND r.out_sched_dep < TIMESTAMP '{ny}-{nm:02d}-01')"


def labels(start: str, end: str):
    y, m = int(start[:4]), int(start[5:])
    while f"{y}-{m:02d}" <= end:
        yield y, m, f"{y}-{m:02d}"
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)


def pick(rows: list[dict]) -> dict:
    """The v2 rule, unchanged: lowest pooled log loss; within TOLERANCE, the simpler policy, then the longer window."""
    best = min(r["log_loss"] for r in rows)
    tied = [r for r in rows if r["log_loss"] <= best + TOLERANCE]
    return min(tied, key=lambda r: (SIMPLICITY[r["policy"]], -r["k"], r["log_loss"]))


def walk_forward(months: dict, stats: list, eval_labels: list[str], label: str = "y_gap", lag: int = LAG) -> list[dict]:
    """Each evaluation month priced with a calibrator from months known `lag` months before it; pooled scores.
    Also the realized/target ratio of the gap cover (claims over expected claims, cost-weighted, overnight rows only)."""
    out = []
    for policy, k in CANDIDATES:
        w_tot = ll = brier = claims = expected = 0.0
        hub_ce: dict = {}
        for mo in eval_labels:
            df = months[mo]
            cal = make_calibrator(policy, k, known_months(stats, mo, lag))
            p = cal(df["p"].to_numpy(), df["hub"].to_numpy())
            y, w, c = df[label].to_numpy(), df["weight"].to_numpy(), df["claim_cost"].to_numpy()
            pc = np.clip(p, EPS, 1 - EPS)
            w_tot += w.sum()
            ll += float(-np.sum(w * (y * np.log(pc) + (1 - y) * np.log(1 - pc))))
            brier += float(np.sum(w * (y - p) ** 2))
            claims += float(np.sum(w * y * c))
            expected += float(np.sum(w * p * c))
            for h in np.unique(df["hub"]):
                mk = (df["hub"] == h).to_numpy()
                a = hub_ce.get(h, [0.0, 0.0])
                hub_ce[h] = [a[0] + float(np.sum((w * y * c)[mk])), a[1] + float(np.sum((w * p * c)[mk]))]
        out.append({"policy": policy, "k": k, "log_loss": ll / w_tot, "brier": brier / w_tot,
                    "realized_over_target": claims / expected if expected else float("nan"),
                    "by_hub": {h: v[0] / v[1] for h, v in hub_ce.items() if v[1]}})
    return out


def _score_months(con, g, start: str, end: str, table: dict) -> dict:
    months = {}
    for y, m, lab in labels(start, end):
        df = con.execute(frame_sql(f"read_parquet('{month_file(y, m)}')", month_predicate(y, m), EVAL_FRAC)).fetchdf()
        df = df[df["overnight"].notna() & df["fare"].notna()].copy()
        df["p"] = g(df)
        df["claim_cost"] = claim_cost(df, table)
        months[lab] = df
    return months


def run_selection() -> dict:
    assert MARKETING, "run with MCP_VARIANT=v3"
    table = gsa_table()
    con = duckdb.connect()
    F.create_stats(con, fit_flights=where("V3_SFIT", "flight_date"), fit_asos=where("V3_SFIT", "obs_utc"))
    src = f"read_parquet('{DEV_GLOB}')"
    (total,) = con.execute(f"SELECT count(*) FROM {src} WHERE {where('V3_SFIT')}").fetchone()
    fit = con.execute(frame_sql(src, where("V3_SFIT", "r.out_sched_dep"), min(1.0, SEL_ROWS / total))).fetchdf()
    print(f"V3_SFIT: {len(fit):,} rows; gap-miss rate {np.average(fit['y_gap'], weights=fit['weight']):.2%}, "
          f"any-miss rate {np.average(fit['y'], weights=fit['weight']):.2%}", flush=True)
    eval_labels = [lab for _, _, lab in labels("2025-10", "2026-08")]
    rows = []
    for name, use in FEATURE_SETS.items():
        print(f"fitting gap model: {name} ...", flush=True)
        g = fit_gbm(fit.assign(y=fit["y_gap"]), use=use, leaves=LEAVES)
        months = _score_months(con, g, FIRST_OOS, "2026-08", table)
        stats = [month_stats(lab, df["hub"], df["y_gap"], df["weight"], df["p"]) for lab, df in months.items()]
        for r in walk_forward(months, stats, eval_labels):
            rows.append({**r, "features": name})
    chosen = pick(rows)
    SELECTION.write_text(json.dumps({"rule": "lowest pooled log loss of the gap label, walk-forward Oct 2025 to Aug 2026, one-month lag; "
                                             "within 0.0002, the simpler policy then the longer window",
                                     "candidates": rows, "chosen": chosen}, indent=2))
    print("\nwalk-forward Oct 2025 to Aug 2026, gap label, one-month lag (lower log loss is better)")
    for r in sorted(rows, key=lambda r: r["log_loss"])[:12]:
        print(f"  {r['features']:15s} {r['policy']:13s} k={r['k']}  logloss {r['log_loss']:.5f}  brier {r['brier']:.5f}  "
              f"realized/target {r['realized_over_target']:.3f}" + ("  <- chosen" if r is chosen else ""))
    return chosen


def fit_final(chosen: dict) -> None:
    assert MARKETING, "run with MCP_VARIANT=v3"
    table = gsa_table()
    con = duckdb.connect()
    F.create_stats(con, fit_flights=where("V3_FIT", "flight_date"), fit_asos=where("V3_FIT", "obs_utc"))
    src = f"read_parquet('{DEV_GLOB}')"
    (total,) = con.execute(f"SELECT count(*) FROM {src} WHERE {where('V3_FIT')}").fetchone()
    fit = con.execute(frame_sql(src, where("V3_FIT", "r.out_sched_dep"), min(1.0, SEL_ROWS / total))).fetchdf()
    use = FEATURE_SETS[chosen["features"]]
    print(f"V3_FIT: {len(fit):,} rows; fitting gap and any-miss models ({chosen['features']}) ...", flush=True)
    g_gap = fit_gbm(fit.assign(y=fit["y_gap"]), use=use, leaves=LEAVES)
    g_any = fit_gbm(fit, use=use, leaves=LEAVES)
    # a data-derived probability floor, as in v1: the observed gap-miss rate of the 2% lowest raw predictions
    raw = g_gap(fit)
    low = raw <= np.quantile(raw, 0.02)
    floor = float(np.average(fit["y_gap"][low], weights=fit["weight"][low]))
    months = _score_months(con, g_gap, "2026-03", "2026-08", table)
    cal_stats = [month_stats(lab, df["hub"], df["y_gap"], df["weight"], df["p"]) for lab, df in months.items()]
    joblib.dump({"gbm_gap": g_gap.model, "gbm_any": g_any.model, "cats": g_gap.cats, "features": g_gap.use,
                 "policy": chosen["policy"], "k": chosen["k"], "lag": LAG, "cal_stats": cal_stats, "floor": floor,
                 "feature_set": chosen["features"], "leaves": LEAVES, "target_loss_ratio": TARGET_LR}, BUNDLE)
    from mcp.monitor import save_state
    save_state(cal_stats, STATE)
    print(f"saved {BUNDLE.name} and {STATE.name}; probability floor {floor:.4f}")


DEMO_MONTHS = [(2026, m) for m in (10, 11, 12)] + [(2027, m) for m in range(1, 10)]   # GSA fiscal year 2027
AUDIT = ROOT / "results" / "v3_audit.json"


def audit_summary() -> dict | None:
    """What the audit (mcp.v3_audit) found, in the few numbers the demo shows: the loss ratio of the cover as it would be
    sold (only connections priced within the cap), by month, and what a different minimum connection time does."""
    if not AUDIT.exists():
        return None
    a = json.loads(AUDIT.read_text())
    sold = a["exposure"][f"offered_within_{WTP_CAP:.0%}_cap"]
    roll = ROOT / "results" / "v3_rolling.json"
    rolling = None
    if roll.exists():                  # the 26-month backtest, which supersedes the six-month window for the sold view
        r = json.loads(roll.read_text())
        s = r["sold_within_cap"]
        rolling = {"months": r["months"], "first": r["first"], "last": r["last"], "loss_ratio": s["pooled_loss_ratio"], "months_above_100": s["months_loss_ratio_above_100"],
                   "weeks": s["weeks"], "weeks_above_100": s["weeks_above_100"]}
    causes, loading = ROOT / "results" / "causes_v3.json", ROOT / "results" / "v3_loading.json"
    gap = None
    if causes.exists():
        c = json.loads(causes.read_text())["all_misses"]
        gap = {"strict": c["gap_strict"], "broad": c["gap_broad"], "carrier": c["carrier"], "late_aircraft": c["late_aircraft"]}
    load = None
    if loading.exists():
        l = json.loads(loading.read_text())
        load = {"lambda": l["frozen"]["lambda"], "unloaded_loss_ratio_out_of_sample": l["unloaded"]["loss_ratio"], "loaded_loss_ratio_out_of_sample": l["loaded"]["loss_ratio"]}
    return {"gap_shares": gap, "loading": load, "rolling": rolling, "window": a["window"], "sold_monthly_loss_ratio": sold["monthly"], "sold_mean_weekly_loss_ratio": sold["mean"],
            "sold_weeks": sold["weeks"], "sold_weeks_above_100": sold["weeks_above_100pct"],
            "mct_realized_over_target": {m: v["all"]["realized_over_target"] for m, v in a["mct"].items()},
            "mct_buffer_realized_over_target": {m: v["all_buffer"]["realized_over_target"] for m, v in a["mct"].items()}}


def refresh_demo_audit() -> None:
    """Put the audit summary into the published demo file without re-scoring anything."""
    path = ROOT / "site" / "prices_v3.js"
    payload = json.loads(path.read_text(encoding="utf-8").removeprefix("window.PRICES_V3 = ").rstrip().rstrip(";"))
    payload["audit"] = audit_summary()
    path.write_text("window.PRICES_V3 = " + json.dumps(payload, separators=(",", ":")) + ";" + chr(10), encoding="utf-8", newline=chr(10))
    print(f"updated prices_v3.js with the audit summary: {payload['audit']}")


def demo_cells(df: pd.DataFrame, table: dict) -> list[dict]:
    """Gap-cover price by hub and connection-time bucket, for overnight-risk connections only (the cover pays nothing
    otherwise). The probability is month-free (the model has no month term); the payout, and so the price and the
    share within the cap, move with the GSA rate of the month."""
    from mcp.model import bucket_of
    df = df[df["overnight"] == 1]
    df = df.assign(bucket=bucket_of(df["slack_min"]))
    out = []
    for (hub, b), g in df.groupby(["hub", "bucket"]):
        w, p, fare = g["weight"].to_numpy(), g["p"].to_numpy(), g["fare"].to_numpy()
        months = {}
        for y, m in DEMO_MONTHS:
            cost = overnight_cost(table, hub, y, m)
            months[f"{y}-{m:02d}"] = {"cost": cost, "within_cap": float(w[price(p, cost) <= WTP_CAP * fare].sum() / w.sum())}
        out.append({"hub": hub, "slack": int(45 + 15 * b), "p": float(np.average(p, weights=w)),
                    "fare": float(np.average(fare, weights=w)), "n": int(len(g)), "months": months})
    return out


def build_demo() -> None:
    """site/prices_v3.js: the frozen v3 model on a 10% sample of March to August 2026 (development data, out of sample
    for the model), priced with GSA rates for October 2026 to September 2027."""
    assert MARKETING, "run with MCP_VARIANT=v3"
    bundle, table = joblib.load(BUNDLE), gsa_table()
    con = duckdb.connect()
    F.create_stats(con, fit_flights=where("V3_FIT", "flight_date"), fit_asos=where("V3_FIT", "obs_utc"))
    from mcp.model import _codes
    parts = []
    for y, m, _ in labels("2026-03", "2026-08"):
        df = con.execute(frame_sql(f"read_parquet('{month_file(y, m)}')", month_predicate(y, m), EVAL_FRAC)).fetchdf()
        df = df[df["overnight"].notna() & df["fare"].notna()]
        df = df.assign(p=bundle["gbm_gap"].predict_proba(_codes(df[bundle["features"]], bundle["cats"]))[:, 1])
        parts.append(df[["hub", "slack_min", "overnight", "fare", "weight", "p"]])
    df = pd.concat(parts, ignore_index=True)
    causes = json.loads((ROOT / "results" / "causes_v3.json").read_text())
    dev = json.loads(DEV_RESULTS.read_text())
    payload = {"hubs": sorted(df["hub"].unique()), "months": [f"{y}-{m:02d}" for y, m in DEMO_MONTHS],
               "cells": demo_cells(df, table),
               "assumptions": {"target_loss_ratio": TARGET_LR, "wtp_cap": WTP_CAP},
               "gap": {h: {"strict": v["gap_strict"], "broad": v["gap_broad"]} for h, v in causes["by_hub"].items()},
               "dev": {"ratio": dev["results"]["primary"]["overall"], "monthly": dev["results"]["primary"]["monthly"]},
               "audit": audit_summary()}
    out = ROOT / "site" / "prices_v3.js"
    out.write_text("window.PRICES_V3 = " + json.dumps(payload, separators=(",", ":")) + ";\n", encoding="utf-8", newline=chr(10))
    print(f"wrote {out.name}: {len(payload['cells'])} cells, {out.stat().st_size / 1024:.0f} KB")


if __name__ == "__main__":
    mode = sys.argv[1] if len(sys.argv) > 1 else "select"
    if mode == "select":
        run_selection()
    elif mode == "fit":
        fit_final(json.loads(SELECTION.read_text())["chosen"])
    elif mode == "demo":
        build_demo()
    elif mode == "demo-audit":
        refresh_demo_audit()
