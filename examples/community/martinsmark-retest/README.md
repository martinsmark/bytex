# Quiet retest · SIM BTC/USDT spot, one-minute bars

Does the old high hold as support after an unusually active breakout?
Freeze the level and the risk unit at the breakout. A breakout alone cannot trigger a buy.

1. Use 24 completed bars plus the preceding close. Require mean true range over the final six ≤ the 24-bar simple ATR. The new close must clear the prior high by at most one ATR on volume ≥ 120% of the prior mean.
2. Within six subsequent bars require a low touching or crossing the level, a green close above it by at most one ATR and below-average volume. A close more than half an ATR below the level cancels the setup.
3. Buy once at market. Divide 100 USDT by the distance to two ATR below the level plus estimated round-trip fees (0.2% of close). Cap signal notional at 20,000 USDT and floor to six decimals. Ignore new entries during pending orders. Keep checking the price stop while the buy fills. If it triggers, cancel the remaining buy and sell only the BTC held.
4. Exit at market on a close at or below the higher of the initial threshold and the highest observed close since signal minus three frozen ATR, or after 60 holding bars with no buy pending. Skip 12 bars after exit and suspend entries after a 1,000 USDT decline from peak settled USDT balance while flat. These are bar-close rules. Gaps, partial fills and slippage can exceed planned risk.

## Reproduce from a fresh repository root

Engine 3019939dab7045b6fc9102ba1a93f1e6407f760e, .NET SDK 10.0.405, Debian 13. Use empty data, plugin and report directories. Only the verification step needs Python 3.

```sh
d=examples/community/martinsmark-retest
dotnet build "$d"
dotnet build src/Bytex.Cli
mkdir -p retest-plugin
cp "$d/bin/Debug/net10.0/Retest.dll" retest-plugin/
dotnet run --project examples/Bytex.Examples -- write-sample-catalog ./retest-data 12000
dotnet src/Bytex.Cli/bin/Debug/net10.0/bytex.dll --plugins ./retest-plugin backtest --config "$d/backtest.json" --output ./reports
python3 "$d/check.py" reports/quiet-retest/result.json
```

TestData.RandomWalkBars uses seed 7 and initial price 50,000. Synthetic UTC window 2025-01-01 00:01 through 2025-01-09 08:00. Cash netting, 100,000 USDT and zero BTC, OHLC path, default engine partial fills and 10 bp maker/taker fees. No overrides.

## Two-run check

Both runs matched on all fields except runStarted, runFinished and elapsedSeconds. 58 orders produced 77 fills and 29 closed positions (10 profitable). Final account 99,294.82710892 USDT. Maximum drawdown 792.31332306 USDT (0.7923%). Gross gain of 343.17607417 USDT was smaller than commissions of 1,048.34896525 USDT, leaving a loss of 705.17289108 USDT. The random walk tests execution and fee sensitivity. It provides no evidence of a profitable market edge.

## Independent checks on the saved replay

Before comparing with the committed result, `check.py` rebuilds USDT cash and BTC inventory from all 77 fills, including split executions. It checks each order quantity, requires nonnegative balances after every fill and verifies zero final BTC. It also scans 12,000 equity samples for the largest peak-to-trough decline. Run Python without optimization so assertions stay active.

On a fresh replay, the ledger recovered 99,294.82710892 USDT and the equity scan recovered 792.31332306 USDT of drawdown. As a negative control, replacing the first commission with zero in a temporary copy failed the fee check. These checks validate accounting and execution consistency on the synthetic input. They do not estimate future returns.

## How the 100 USDT risk budget behaved

On this sample the initial stop and estimated fees determined 28 entry sizes. The 20,000 USDT notional cap limited the other one. Of the 29 exits, 10 hit a closing-price threshold, 18 reached the time limit and one closed at shutdown.

Eight positions lost more than 100 USDT. The sizing rule uses the signal close and the initial stop, but a close can cross the threshold before an order goes out. Execution prices can differ from either signal close. For example, the first trade bought 0.395333 BTC and had the largest loss.

| Component | USDT |
| --- | ---: |
| Change between the two signal closes, times quantity | −78.10594081 |
| Difference between the actual fills and those closes | −11.12629947 |
| Entry and exit commissions | −39.50165522 |
| Net realized PnL | −128.73389550 |

### Optional decision check

After the replay and ledger check above, run this from the repository root with Python 3.10+ and PyArrow available. Tested with Python 3.12.16 and PyArrow 25.0.1. Only this extra check needs PyArrow.

```sh
python3 examples/community/martinsmark-retest/signals.py retest-data reports/quiet-retest/result.json
```

The script reads the single Parquet segment from a fresh sample directory. It uses exact fractions to scan for breakouts and retests, then checks all 58 order times, sides and quantities. It uses fill completion times to check the price stop during pending entries and start the holding clock once filled and checks that the settled drawdown gate never activated. It also reconciles each closed position against the fills. It does not model the exchange or test the drawdown halt on a different price path.

The scan found 69 setups. Of these, 24 were invalidated, 16 expired and 29 led to trades. In separate copies, the check rejected an entry one minute early, an extra 0.000001 BTC on the first buy, an exit one minute late and a premature shutdown exit. AI assisted with implementation and local verification.

## Does the drawdown halt stop a valid entry?

After the normal replay above, run this optional check from the repository root with Python 3.10+ and the standard library.

```sh
python3 examples/community/martinsmark-retest/drawdown.py
```

The original sample never hit the halt. This check runs three synthetic 85-minute scenarios through the CLI in temporary directories. Each reuses the sample instrument and compiled plugin. A profitable trade raises settled cash to 100,203.279516 USDT. The next trade buys 0.4 BTC at 49,991.21 and gaps down. Only the exit price differs. The same third setup arrives after cooldown in every run.

| Second exit price | Decline from peak settled cash, including fees | Third entry |
| ---: | ---: | --- |
| 47,588.80 | 999.996004 USDT | Filled |
| 47,588.79 | 1,000.000000 USDT | Blocked |
| 47,588.78 | 1,000.003996 USDT | Blocked |

The check reconstructs expected cash from prices, quantity and both fees. It checks orders, execution times, commissions and the ending balance. All three cases passed. Two deliberately altered builds failed at exactly 1,000 USDT. One used a strict greater-than comparison and the other measured losses from initial cash. AI assisted with fixture design and execution.

This rule controls subsequent entries. The gap itself can exceed the 100 USDT sizing budget, and the final trade in the first scenario incurs another round of fees at shutdown.

## What happens if the price breaks support during a partial buy?

The same `drawdown.py` command checks four additional low-volume paths. With one BTC per minute and a 10% participation limit, the simulator can fill only 0.1 BTC per bar. The 0.4 BTC entry starts at 49,991.21. At the next close of 49,700, the second fill has already executed. The strategy cancels the remaining 0.2 BTC and submits a single exit for the 0.2 BTC held. It fills over the next two bars at 49,600 and 49,300. The loss including fees is 98.980121 USDT. Waiting for the whole buy to complete on the same path lost 318.560121 USDT.

Two controls straddle the initial threshold of 49,841.1925. A close of 49,841.19 cancels the remainder immediately. At 49,841.20 the buy continues until the next close of 49,600. Another path rises to 50,200 during entry and then closes at 50,000, testing the higher trailing threshold of 50,004.97375. Each path checks every fill and the final balances.

These results assume the supplied single-strategy SIM configuration and zero command latency. They do not model live cancellation races or guarantee a maximum loss. AI assisted with implementation and offline testing.
