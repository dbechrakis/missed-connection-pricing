# Missed-Connection Protection Pricing

[![CI](https://github.com/dbechrakis/missed-connection-pricing/actions/workflows/ci.yml/badge.svg)](https://github.com/dbechrakis/missed-connection-pricing/actions/workflows/ci.yml)

**What should a travel agency charge to protect a flight connection, and when should it refuse to sell?** A price for every hub, airline and connection time, built from 8.1 million real US flights and served by a live API.

**[Try the live demo](https://dbechrakis.github.io/missed-connection-pricing/)** · [One-page decision memo](docs/decision-memo.md) · [Live API](https://missed-connection-api.orangepond-baf85580.germanywestcentral.azurecontainerapps.io/docs) · [Scoreboard of predictions](SCOREBOARD.md)

[![The live page: who pays when a connection is missed, and the price of one connection](docs/page.png)](https://dbechrakis.github.io/missed-connection-pricing/)

## In plain words

A traveller pays a small fee when booking. If they miss their connection, the agency pays for the hotel night or the new ticket. The plan is to pay out 65 of every 100 collected and keep 35 for costs and profit. That share is called the **loss ratio**.

## The answer

1. **Price each connection separately.** Prices fixed before the test ran a **60.5%** loss ratio on **37.1 million** unseen connections. One flat price would have run **117%** if risky connections buy more.
2. **Refuse where the price is too big a share of the fare.** At four of the five hubs, most connections under about an hour need a price above 10% of the fare.
3. **Cover the gap airlines leave.** They already pay when the delay is their fault. In **40.6% to 72.5%** of misses it is not, and nobody pays for the hotel.
4. **Limit how much you sell in one week.** Weather hits everyone at once. In a 26-month backtest the gap cover ran 75%, and no price removes the bad weeks.

## Why you can trust it

- **Rules first, results second.** 62 entries across [fourteen documents](preregistrations): 57 predictions, each with a pass rule fixed before the result was read, and 5 questions with no prediction.
- **Failures are published.** 17 are graded so far: 9 passed and 8 failed. Those were read on data that was already public.
- **The harder test is still open.** 39 predictions are on months that BTS had not published when they were written.

## How it works

```mermaid
flowchart LR
    A["US flights, delay causes,<br/>fares, hotel rates"] --> B["Connections<br/>at 5 hubs"]
    B --> C["Chance<br/>of a miss"]
    C --> D["Price and<br/>offer rule"]
    D --> E["Demo · API · CLI"]
```

The API runs in a container on Azure, takes its model from an MLflow registry and costs €0. Every release ends with a live test.

```bash
curl "https://missed-connection-api.orangepond-baf85580.germanywestcentral.azurecontainerapps.io/gap-quote?hub=ORD&minutes=90&month=2026-12&mct=60"
```

## Run it

```bash
pip install -r requirements.lock
cd src && python -m mcp.score --gap --hub ORD --minutes 90 --month 2026-12 --mct 60
uvicorn mcp.api:app        # docs at http://127.0.0.1:8000/docs
```

## Limits

- **Nobody has been offered this cover yet**, so demand is untested. The [experiment](docs/experiment-plan.md) and the [survey](docs/survey-instrument.md) are written and ready.
- **Flights are real, connections are modelled** from real route traffic. An agency's own bookings would replace that assumption.
- **Claims cannot be paid on the night.** The official delay cause is published about two months later.

**Go deeper:** [Full write-up](DETAILS.md) · [Product brief](docs/product-brief.md) · [Method](docs/method.md) · [Validation](VALIDATION.md) · [Pre-registrations](preregistrations/PREREGISTRATION_2026H2.md) · [Decision log](docs/decisions.md)

Built by [Dimitris Bechrakis](https://github.com/dbechrakis) · MIT License · public data only, no company data
