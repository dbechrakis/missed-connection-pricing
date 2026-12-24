# Product brief: the gap cover

**Status:** proposal, built on public data only. It says what to build and how to learn. It is not evidence that travellers want it.

## The problem

A traveller with a connection can end up stuck overnight. When the airline caused it, the airline pays the hotel. When weather or air traffic control caused it, nobody does.

## The product

| | |
| --- | --- |
| **Who** | Travellers booking one itinerary with a connection at one of five US hubs, on one airline |
| **Pays when** | They miss the connection, the next flight is the next day, and BTS does not code the inbound delay to the airline |
| **Pays what** | The government hotel-and-meals rate for that hub and month: $198 to $295 a night |
| **Costs** | $5 to $14 for long connections, $81 to $134 for the tightest |
| **Offered when** | The price is at most 5% of the fare. Otherwise show a warning or a longer connection |
| **Not covered** | An onward flight the airline cancels, separate tickets, arriving at the gate late through one's own fault |

Every condition can be checked from public data, so a claim needs no receipts.

## How we would know it works

| Metric | Target |
| --- | --- |
| **Margin per offer shown** (the main one): attach rate × (price − expected claim) | Positive and rising |
| Loss ratio | 65%. It takes about 202 weeks to know to ±10%, so it cannot steer the launch |
| Attach rate | Set after the first read. Unknown today |
| Booking conversion, complaints, refunds | No worse than the group that sees no offer |
| Satisfaction after a claim | Set after the first claims |

## The experiment

Four groups: no offer, and an offer at 0.8×, 1.0× and 1.25× the model price. Two wordings: "covers your hotel when the airline won't" and "covers a missed connection".

| Question | Travellers shown an offer, if 2% buy |
| --- | --- |
| Does a price or a wording change sales by 20%? | 21,109 per group |
| Do risky connections buy more, beyond what the price explains? | 50,737 |

The analysis and the go or no-go rule are fixed in advance in the [experiment plan](experiment-plan.md). A cheaper first step is the [survey](survey-instrument.md).

## Running it

- **Every week:** a cap on policies per hub. Review a hub when claims run well above expected two weeks in a row.
- **Every month:** score the month that BTS has just published and report drift by hub (`python -m mcp.monitor`).
- **On the day:** a manual switch stops sales at an airport in severe weather.

## What must be answered before launch

1. **Is it insurance** where it would be sold? Legal has to answer. It can end the project.
2. **What is each airline's real minimum connection time?** It moves the price more than anything else tested.
3. **How do we pay on the night?** The official cause arrives about two months later.
4. **What do commission and handling cost?** At about $10 a policy and a 75% loss ratio, $2.52 is left before them.

*More: [everything only an agency can supply](archive/agency-inputs.md), [what the market charges](archive/market-evidence.md), and the [full brief](archive/product-brief.md) with the sample-size tables, the roadmap and the first version of the product.*
