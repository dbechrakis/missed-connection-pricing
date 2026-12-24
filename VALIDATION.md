# How it was tested

The short version. The [full record](docs/archive/VALIDATION.md) has every table, every correction and the frozen file hashes.

> **Looking for "Part 5", "5G" or "7J"?** The code, the result files and the locked predictions use those numbers. They are sections of the [full record](docs/archive/VALIDATION.md).

## The rules

1. **Predict first.** The method, the frozen model files and the pass rule are written down before a result is read ([all of them](preregistrations)).
2. **Read once.** Each test is graded on its first read. Later looks at the same months are marked exploratory.
3. **Publish everything.** A failed prediction is reported as clearly as a passed one ([scoreboard](SCOREBOARD.md)).

## What came out

"Loss ratio" is the share of the money collected that is paid out. The target is 65%.

| Test | Result | Verdict | Details |
| --- | --- | --- | --- |
| The cover that pays on every miss, January to August 2026, 37.1 million connections | **60.5%** [55.4, 66.1] | On target | 3C |
| The same with one flat price, if risky connections buy more | **117%** | Flat pricing breaks | 3C |
| The gap cover, 26 backtest months, 2024 to 2026 | 68% overall, **75%** as it would be sold | Loses money in bad months | 5I |
| The gap cover, 44 earlier months, 2019 to 2023 | **0.96** of expected claims, 60.6% as sold | On target | 7B |
| The same months, three other ways of fitting the model | 68% to 71% as sold | The 60.6% is the exception | 7I |
| Separate tickets, 3.2 million connections in 2026 | **1.16** of expected claims | **Failed** | 6B |

The 26 backtest months are development evidence, not a clean test: the model was chosen on part of them.

## What failed

17 predictions are graded: 9 passed and 8 failed.

- **The price for separate tickets was too low.** Its level kept rising, and data arrives about two months late.
- **Five of eight backcast predictions failed.** Two examples: the price loading helped by 2.9 points and needed 3.0, and following recent months more closely made prices worse, not better.
- **Whether airlines changed how they code delays is not settled.** The control test failed, so nothing is claimed.
- **Three timetable features helped more than predicted.** The prediction was no real gain. There is one, and it is small: under half a percent.

## What is still open

| Read when | Months tested | What is tested |
| --- | --- | --- |
| Early February 2027 | September to November 2026 | Both covers, the price loading, the separate-ticket repair |
| Early May 2027 | December 2026 to February 2027 | The separate-ticket price with a loading |
| After May and after August 2027 are published | March to August 2027 | The seasonal price, shared and by hub |

These months had not been published when the predictions were written. Those rows are the strongest test here.

## What this cannot show

- **Connections are modelled.** Flights, delays and fares are real. Which passengers connected is estimated from route traffic.
- **The minimum connection time is assumed** at 45 minutes. At 60 the gap cover would pay out 1.57 times what its price expects.
- **Demand is unknown.** Nobody has been offered the cover.
- **The order of the 17 graded predictions rests on my own commits.** Their data was already public, and their tags were added later. This is why the open tests matter more.

## Check it yourself

```bash
pip install -r requirements.lock
python -m pytest          # also checks the numbers on these pages
```

The steps to rebuild everything from the raw files are in the [full write-up](docs/archive/DETAILS.md#evidence-and-reproduction).
