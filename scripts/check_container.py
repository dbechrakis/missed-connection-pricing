"""CI gate: a running API container must answer exactly what the code answers, and report the frozen hashes.

    PYTHONPATH=src python scripts/check_container.py http://127.0.0.1:8000

Queries every hub x airline (and all airlines) x several connection times x the three next-flight cases, compares each
JSON answer with mcp.service directly, checks invalid input is refused, and checks /model's SHA-256 values are the
ones frozen in VALIDATION.md. The live endpoint (/v2/quote-live) is compared with mcp.live over the same grid. Exits 1 on
any difference. Needs the serving dependencies (requirements-api.txt) for mcp.live.
"""
from __future__ import annotations

import json
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from mcp.live import LiveQuoteService
from mcp.service import PriceService
from mcp.service_gap import MCT_OPTIONS, GapCoverService

ROOT = Path(__file__).resolve().parents[1]


def get(base: str, path: str, **params):
    url = f"{base}{path}" + (("?" + urllib.parse.urlencode(params)) if params else "")
    try:
        with urllib.request.urlopen(url, timeout=10) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"{}")


def main(base: str) -> int:
    svc, errors, checked = PriceService.from_site(), [], 0
    for hub in svc.hubs:
        for airline in [None, *svc.carriers[hub]]:
            for minutes in (45, 59, 60, 90, 150, 225):
                for nxt in ("typical", "same", "next"):
                    params = {"hub": hub, "minutes": minutes, "next_flight": nxt, **({"airline": airline} if airline else {})}
                    status, body = get(base, "/quote", **params)
                    want = json.loads(json.dumps(svc.quote(hub, minutes, airline, nxt)))
                    checked += 1
                    if status != 200 or body != want:
                        errors.append(f"{params}: status {status}, differs from the core")
    for bad in ({"hub": "ORD", "minutes": 30}, {"hub": "XXX", "minutes": 60}, {"hub": "ORD", "minutes": 60, "next_flight": "soon"}):
        status, _ = get(base, "/quote", **bad)
        if status != 422:
            errors.append(f"{bad} should be refused with 422, got {status}")
    gap = GapCoverService.from_site()
    for hub in gap.hubs:
        for month in (gap.months[0], gap.months[6]):
            for mct in MCT_OPTIONS:
                for minutes in (60, 75, 90, 135, 240):
                    status, body = get(base, "/gap-quote", hub=hub, minutes=minutes, month=month, mct=mct)
                    want = json.loads(json.dumps(gap.quote(hub, minutes, month, mct)))
                    checked += 1
                    if status != 200 or body != want:
                        errors.append(f"gap {hub} {month} {mct} {minutes}: status {status}, differs from the core")
    for bad in ({"hub": "ORD", "minutes": 40, "month": gap.months[0], "mct": 45}, {"hub": "ORD", "minutes": 90, "month": "2030-01"}):
        status, _ = get(base, "/gap-quote", **bad)
        if status != 422:
            errors.append(f"{bad} should be refused with 422, got {status}")
    live = LiveQuoteService(svc)
    for hub in svc.hubs:
        for airline in [None, *svc.carriers[hub]]:
            for minutes in (45, 90, 225):
                for nxt in ("typical", "next"):
                    params = {"hub": hub, "connection_minutes": minutes, "next_flight": nxt, **({"airline": airline} if airline else {})}
                    status, body = get(base, "/v2/quote-live", **params)
                    want = json.loads(json.dumps(live.quote(hub, minutes, airline, nxt)))
                    checked += 1
                    if status != 200 or body != want:
                        errors.append(f"live {params}: status {status}, differs from the core")
    for bad in ({"hub": "ORD", "connection_minutes": 30}, {"hub": "XXX", "connection_minutes": 60}):
        status, _ = get(base, "/v2/quote-live", **bad)
        if status != 422:
            errors.append(f"live {bad} should be refused with 422, got {status}")
    status, health = get(base, "/health")
    if health.get("model_sha256") != live.model_info["artifact_sha256"]:
        errors.append(f"/health reports model {health.get('model_sha256')}, expected {live.model_info['artifact_sha256']}")
    status, model = get(base, "/model")
    validation = (ROOT / "docs" / "archive" / "VALIDATION.md").read_text(encoding="utf-8")
    for name, h in model.get("artefact_sha256", {}).items():
        if not h or h not in validation:
            errors.append(f"/model reports {name} hash {h}, not the one frozen in VALIDATION.md")
    print(f"{checked} quotes compared, {len(errors)} problems")
    for e in errors[:20]:
        print("  ", e)
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8000"))
