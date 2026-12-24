# Decision memo: missed-connection protection

**To:** Head of ancillaries, generic online travel agency · **From:** Dimitris Bechrakis · **Evidence:** public US data only

Should we sell protection against missed connections, at what price, and where should we refuse?

## Recommendation

1. **Do not sell a cover that pays on every miss.** On one ticket the airline already rebooks for free, and it pays the hotel when the disruption is its fault. BTS codes put **27.5%** of misses on the airline and **31.9%** more on late-arriving aircraft.
2. **Sell the gap instead.** Pay the official hotel-and-meals rate when a miss means a night away and the cause is weather or air traffic control. That gap is **40.6% to 72.5%** of missed connections. The average price is about **$35** per connection at overnight risk.
3. **Price each connection separately.** Prices fixed before the test ran a **60.5%** loss ratio on 37.1 million unseen connections, against a 65% target. One flat price runs **117%** if risky connections buy more.
4. **Refuse where the price is above 5% of the fare.** That leaves **39%** of the connections at overnight risk. For the rest, warn the traveller or show a longer connection.
5. **Cap what we sell per hub and week.** Weather hits everyone at once, and no price removes that.

## What it can cost us

| Record | Sold within the 5% cap |
| --- | --- |
| 2024 to 2026, 26 backtest months | **75%** loss ratio, 6 of 26 months above 100%, 28 of 114 weeks above 100%, worst week 248% |
| The same with a price loading, 19 out-of-sample months | 77.8% down to 70.4% |
| 2019 to 2023, 44 months, the pre-registered method | **60.6%** loss ratio, 1 of 44 months above 100% |
| 2019 to 2023, three other ways of fitting the model | 68% to 71% |

- All of this is before commission, payment fees and handling.
- A weekly stop-loss at 100% would cost about 5.1% of premium over the whole record, and 8.6% over the last 26 months.
- Claims run 27% above expected in June and July and 28% below in November. A seasonal price is frozen and will be tested on March to August 2027.

## What could make this wrong

- **The minimum connection time.** We assume 45 minutes everywhere. If it is really 60, claims run **1.57 times** the price's assumption. Each airline's own minimum, from the booking system, fixes most of this.
- **Demand.** Nobody has been offered this cover. Public data cannot say who buys or at what price.
- **Late claims, coded by airlines.** The official delay cause is published about two months later, and airlines code their own delays. We need a provisional rule and a second source before launch.
- **Slow learning.** Knowing the loss ratio to ±10% takes about 202 weeks, however many policies we sell.

**Separate tickets:** do not sell at today's prices. On 3.2 million connections in 2026 the claims came in **16% above** what the price expected. A repair is frozen and waiting for new data.

## Next step

Approve a four-week pricing experiment on the gap cover at one hub: Dallas or Chicago, where the gap is largest. Use each airline's own minimum connection time, set the exposure cap and agree the stop rule first ([experiment plan](experiment-plan.md)).

*The first read of the September to November 2026 test is planned for early February 2027. That was decided before any of the data exists. Full memo, with both dated editions: [archive](archive/decision-memo.md).*
