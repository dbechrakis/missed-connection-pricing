# Missed-Connection Protection Pricing

[![CI](https://github.com/dbechrakis/missed-connection-pricing/actions/workflows/ci.yml/badge.svg)](https://github.com/dbechrakis/missed-connection-pricing/actions/workflows/ci.yml)

**Should an online travel agency sell protection against a missed flight connection? At what price, and where should it refuse to sell?**

This project answers with a price for every hub, airline and connection time. It is built from 8.1 million real US flights and served by a live API. It was then tested on months the model had never seen, with every prediction and its pass rule written down before the result was read.

**[Try the live demo](https://dbechrakis.github.io/missed-connection-pricing/)** · [Live API](https://missed-connection-api.orangepond-baf85580.germanywestcentral.azurecontainerapps.io/docs) · [One-page decision memo](docs/decision-memo.md) · [Scoreboard of predictions](SCOREBOARD.md)

[![Demo: chance of a miss, claim cost, price and the offer decision for one connection](docs/portfolio-overview.jpg)](https://dbechrakis.github.io/missed-connection-pricing/)

## In plain words

A traveller pays a small fee when booking. If they miss their connection, the agency pays for the hotel night or the new ticket. The fee has to be high enough to cover those claims, but low enough that people still buy it.

The **loss ratio** is claims paid divided by fees collected. A target of 65% means that out of every 100 collected, 65 go back to travellers and 35 cover costs and profit. Below the target, the agency makes money. Above 100%, it pays out more than it takes in.

## The answer

1. **Price each connection separately.** Prices frozen before the test ran a **60.5% loss ratio** against a 65% target, a little better than planned, on **37.1 million** unseen connections (January to August 2026). One flat price would have run **117%** if risky connections buy more.
2. **Refuse where the price is too big a share of the fare.** At Denver, Charlotte, Dallas and Chicago, fewer than half of the connections under about an hour fit within a 10% price cap.
3. **Cover the gap airlines leave.** Airlines already pay when the delay is their fault. **40.6% to 72.5%** of misses fall in a gap nobody covers, so the product worth building pays the hotel night in that gap.
4. **Cap the exposure, because a price alone is not enough.** Sold as designed, the gap cover ran a 75% loss ratio over 26 backtest months. Weather hits whole weeks at once, and no price loading removes that.

## Why it is different

- **Pre-registered, read once.** 62 entries across [fourteen documents](preregistrations): 57 predictions, each with a pass rule fixed before the result was read, and 5 questions with no prediction, reported either way. 17 are graded so far: 9 passed and 8 failed, and the failures are reported next to the passes in the [scoreboard](SCOREBOARD.md). Those 17 were read on data that was already public, so their order rests on my commit times. The stronger test is still to come: 39 predictions are on months that BTS had not published when they were written.
- **It found its own weak spot.** An audit of the model's assumptions changed the product from "insure every miss" to "insure the gap airlines do not pay for".
- **It is a working service.** Not a notebook.

## In production

| | |
|---|---|
| Serving | FastAPI in a non-root, read-only container on Azure Container Apps, scaling from 0 to 1. Each request runs the frozen model |
| Registry | MLflow on Databricks Free Edition, alias `@champion`. `/health` reports the model's hash |
| Deployment | A `v*` tag fetches `@champion`, refuses a file whose hash differs, deploys through OIDC with no stored Azure key and ends with a live smoke test ([`release.yml`](.github/workflows/release.yml)) |
| Cost | €0, inside the Container Apps free grant, with a budget alert |

```bash
curl "https://missed-connection-api.orangepond-baf85580.germanywestcentral.azurecontainerapps.io/gap-quote?hub=ORD&minutes=90&month=2026-12&mct=60"
```

This asks for the gap cover on a 90 minute connection at Chicago in December. It answers with a price of $40.08, or $46.49 with the safety margin now under test, for a night away that happens on 10.9% of such connections, and with the advice to offer it only on some of them. `/v2/quote-live` prices the older cover, which pays on every miss.

The first call after an idle spell takes a few seconds while the container starts.

## How it works

```mermaid
flowchart LR
    A["BTS flights, delay causes<br/>DB1B fares, GSA hotel rates"] --> B["Connections at 5 hubs"]
    B --> C["Chance of a miss"]
    C --> D["Price table<br/>hub × airline × minutes"]
    D --> E["Offer rule"]
    E --> F["Demo · CLI · API"]
```

Every flight, cancellation and delay cause is real. Which passengers connected is modelled from real route traffic, and the [validation](VALIDATION.md) tests how much that assumption matters.

## Run it

```bash
pip install -r requirements.lock
cd src && python -m mcp.score --gap --hub ORD --minutes 90 --month 2026-12 --mct 60
uvicorn mcp.api:app        # docs at http://127.0.0.1:8000/docs
```

Rebuilding everything from raw data takes about 3 GB of downloads and two hours of compute. The steps are in [DETAILS.md](DETAILS.md).

## Limits

- **Demand is untested.** Nobody has been offered this cover yet. The [experiment plan](docs/experiment-plan.md) and a [demand survey](docs/survey-instrument.md) are written and ready.
- **Connections are modelled.** 97.7% of real connecting passengers are on a modelled route, but the agency's own itineraries would replace the assumption.
- **Claims cannot be paid on the night.** The trigger needs the official delay cause, which is published about two months later.
- **The next clean test is still open.** September to November 2026 is read once, when its data is published in early 2027.

All 14 original limits and their status are in [DETAILS.md](DETAILS.md#what-this-does-not-show).

## Go deeper

[Decision memo](docs/decision-memo.md) · [Product brief](docs/product-brief.md) · [Method](docs/method.md) · [Validation](VALIDATION.md) · [Pre-registrations](preregistrations/PREREGISTRATION_2026H2.md) · [Decision log](docs/decisions.md) · [Full write-up](DETAILS.md)

Data: [BTS On-Time](https://transtats.bts.gov/DatabaseInfo.asp?QO_VQ=EFD), [BTS DB1B](https://transtats.bts.gov/DatabaseInfo.asp?QO_VQ=EFI), [IEM ASOS weather](https://mesonet.agron.iastate.edu/request/download.phtml), GSA per-diem rates. All public, no company data.

Built by [Dimitris Bechrakis](https://github.com/dbechrakis) · MIT License
