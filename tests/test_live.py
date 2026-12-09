"""The live endpoint (/v2/quote-live): the frozen model run per request must agree with the price table it replaces.

The table (site/prices.js) is a passenger-weighted mean over every development connection in a cell. The live quote
scores the cell's 400 reference connections (serving/v1_reference.npz). Scored at their own connection times, those
reproduce the table's cell mean up to the sampling error measured when the file was built. The tolerances below are
that error with a margin, and a quote's decision may differ from the table's only where the table's share sits within
the share tolerance of a threshold. At the requested minute the quote moves within the bucket by design, which is why
the comparison uses each connection's own time.
"""
import io
import json
import logging

import numpy as np
import pytest
from fastapi.testclient import TestClient

from mcp import api
from mcp.live import REFERENCE, LiveQuoteService
from mcp.service import OFFER_AT, REFUSE_AT, PriceService

TOL_P = 0.001          # absolute, on P(miss)
TOL_PRICE = 0.02       # relative, on the price (prices are rounded to the cent, so small ones need room)
TOL_SHARE = 0.04       # absolute, on the share of connections within the price cap

table = PriceService.from_site()
live = LiveQuoteService(table)
client = TestClient(api.app)


def decision(share: float) -> str:
    return "offer" if share >= OFFER_AT else "do_not_offer" if share <= REFUSE_AT else "offer_selectively"


@pytest.mark.parametrize("next_flight", ["typical", "same", "next"])
def test_every_cell_of_the_table_is_reproduced_by_the_model_within_tolerance(next_flight):
    problems = []
    for (hub, carrier, slack), cell in table._cells.items():
        q = live.quote(hub, slack, None if carrier == "ALL" else carrier, next_flight, own_minutes=True)
        want_price, want_share = cell[f"price_{next_flight}"], cell[f"offer_{next_flight}"]
        if abs(q["p_miss"] - cell["p"]) > TOL_P:
            problems.append((hub, carrier, slack, "p", q["p_miss"], cell["p"]))
        if abs(q["price"] - want_price) > TOL_PRICE * want_price:
            problems.append((hub, carrier, slack, "price", q["price"], want_price))
        if abs(q["share_within_price_cap"] - want_share) > TOL_SHARE:
            problems.append((hub, carrier, slack, "share", q["share_within_price_cap"], want_share))
        near_threshold = min(abs(want_share - OFFER_AT), abs(want_share - REFUSE_AT)) <= TOL_SHARE
        if q["decision"] != decision(want_share) and not near_threshold:
            problems.append((hub, carrier, slack, "decision", q["decision"], decision(want_share)))
    assert not problems, problems[:10]


def test_the_reference_file_covers_every_cell_with_finite_features():
    ref = np.load(REFERENCE)
    assert len(ref["cell_start"]) == len(table._cells) and np.isfinite(ref["X"]).all()
    assert {(h, c, int(s)) for h, c, s in zip(ref["cell_hub"], ref["cell_carrier"], ref["cell_slack"])} == set(table._cells)


def test_the_requested_minutes_reach_the_model():
    short, long = live.quote("ORD", 45, "UA"), live.quote("ORD", 59, "UA")
    assert short["bucket"] == long["bucket"] and short["p_miss"] > long["p_miss"]


def test_a_quote_reports_the_model_it_used():
    m = live.quote("ATL", 90)["model"]
    assert m["registry_name"] == "missed_connection_pmiss" and len(m["artifact_sha256"]) == 64
    assert m["artifact_sha256"] == api.service.provenance()["artefact_sha256"]["v1"]
    assert m["reference_connections_per_cell"] == 400


def test_the_endpoint_returns_the_service_quote():
    r = client.get("/v2/quote-live", params={"hub": "ord", "connection_minutes": 75, "airline": "ua", "next_flight": "next"})
    assert r.status_code == 200
    assert r.json() == json.loads(json.dumps(live.quote("ORD", 75, "UA", "next")))


@pytest.mark.parametrize("params, detail", [
    ({"hub": "ORD", "connection_minutes": 30}, "greater than or equal to 45"),
    ({"hub": "ORD", "connection_minutes": 300}, "less than or equal to 225"),
    ({"hub": "ORD"}, "Field required"),
    ({"hub": "ORD", "connection_minutes": "soon"}, "valid integer"),
    ({"hub": "ORD", "connection_minutes": 60, "next_flight": "tomorrow"}, "typical"),
    ({"hub": "XXX", "connection_minutes": 60}, "unknown hub"),
    ({"hub": "ORD", "connection_minutes": 60, "airline": "ZZ"}, "not listed at ORD"),
    ({"hub": "ORDX", "connection_minutes": 60}, "at most 3 characters"),
])
def test_bad_input_is_refused_with_a_clear_422(params, detail):
    r = client.get("/v2/quote-live", params=params)
    assert r.status_code == 422 and detail in json.dumps(r.json())


def test_health_reports_the_served_model_hash():
    h = client.get("/health").json()
    assert h["status"] == "ok" and h["model_sha256"] == live.model_info["artifact_sha256"]


def test_each_request_logs_one_json_line_with_latency_and_no_query_string():
    stream = io.StringIO()
    handler = logging.StreamHandler(stream)
    api.log.addHandler(handler)
    try:
        client.get("/v2/quote-live", params={"hub": "DEN", "connection_minutes": 100, "airline": "UA"})
    finally:
        api.log.removeHandler(handler)
    line = json.loads(stream.getvalue().strip().splitlines()[-1])
    assert line["path"] == "/v2/quote-live" and line["status"] == 200 and line["latency_ms"] >= 0
    assert set(line) == {"event", "method", "path", "status", "latency_ms"} and "DEN" not in stream.getvalue()


def test_the_interview_notes_quote_the_tolerances_this_test_uses():
    from pathlib import Path
    notes = (Path(__file__).resolve().parents[1] / "docs" / "INTERVIEW_NOTES.md").read_text(encoding="utf-8")
    assert f"{TOL_P} on the probability" in notes and f"{TOL_PRICE:.0%} on the price" in notes
    assert f"{TOL_SHARE} on the share" in notes and f"{live.k} real development connections" in notes
