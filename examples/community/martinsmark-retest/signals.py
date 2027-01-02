"""Optional decision audit for the fresh 12,000-bar SIM sample. No plugin code is loaded."""
import json
import sys
from collections import Counter
from decimal import Decimal
from fractions import Fraction as F
from pathlib import Path

import pyarrow.parquet as pq


def audit(catalog, report):
    # Read only the one segment produced by the sample command in a new directory.
    segment, = (catalog / "bars").glob("*/segments/*.parquet")
    bars = pq.read_table(segment).to_pydict()
    times = bars["EventTime"]
    minute = 60_000_000_000
    start = 1735689600000000000  # 2025-01-01 UTC
    assert times == bars["CreatedTime"] == [start + n * minute for n in range(1, 12001)]
    op, hi, lo, close, volume = ([F(v) for v in bars[name]]
                                 for name in ("Open", "High", "Low", "Close", "Volume"))
    tr = [None] + [max(hi[i] - lo[i], abs(hi[i] - close[i-1]), abs(lo[i] - close[i-1]))
                   for i in range(1, len(times))]
    orders = iter(report["orders"])
    assert len(report["positions"]) == 29
    counts = Counter()

    def match(index, side, size):
        order = next(orders, None)
        assert order, (side, index, "missing order")
        actual = order["createdTime"], order["side"], F(order["quantity"])
        expected = times[index], side, size
        assert actual == expected, (actual, expected)
        assert order["status"] == "filled" and order["tsLast"] >= order["createdTime"]
        return (order["tsLast"] - times[0]) // minute

    # The ledger check already verifies the balance. Confirm that the settled
    # drawdown gate never binds before scanning the full sample for entries.
    cash = peak = F(100000)
    for pos in report["positions"]:
        cash += F(pos["realizedPnl"].split()[0])
        peak = max(peak, cash)
        assert peak - cash < 1000, "sample requires drawdown suspension"

    i = 25
    while i < len(times):
        level = max(hi[i-24:i])
        if close[i] <= level:
            i += 1
            continue
        atr = sum(tr[i-24:i]) / 24
        mean = sum(volume[i-24:i]) / 24
        if (volume[i] * 5 < 6 * mean or close[i] > level + atr
                or sum(tr[i-6:i]) > 6 * atr):
            i += 1
            continue

        counts["setups"] += 1
        for j in range(i + 1, min(i + 7, len(times))):
            if close[j] < level - atr / 2:
                counts["invalidated"] += 1
                i = j + 1
                break
            if not (lo[j] <= level < close[j] <= level + atr
                    and close[j] > op[j] and volume[j] < mean):
                continue

            stop = level - 2 * atr
            loss = close[j] - stop + close[j] / 500
            lots = min(100_000_000 // loss, 20_000_000_000 // close[j])
            size = F(lots, 1_000_000)
            assert size * loss <= 100 and size * close[j] <= 20_000
            counts["notional" if (size + F(1, 1_000_000)) * loss <= 100 else "risk"] += 1
            first = max(j + 1, match(j, "buy", size))
            for k in range(j + 1, min(first + 60, len(times))):
                threshold = max(stop, max(close[j:k+1]) - 3 * atr)
                if k < first:
                    assert close[k] > threshold, "sample should have canceled a partial entry"
                    continue
                if close[k] <= threshold or k == first + 59:
                    counts["stop" if close[k] <= threshold else "timeout"] += 1
                    last = match(k, "sell", size)
                    i = max(k + 1, last) + 12
                    break
            else:
                # OnStop flattens a remaining position at the end of the replay.
                match(len(times) - 1, "sell", size)
                counts["shutdown"] += 1
                i = len(times)
            break
        else:
            counts["expired"] += 1
            i += 7
    assert next(orders, None) is None, "unexpected order"
    assert counts["stop"] + counts["timeout"] + counts["shutdown"] == 29
    # Separate decision-close movement, execution differences and commissions.
    closes = dict(zip(times, close))
    worst = F(0)
    for pos, entry, exit_order in zip(report["positions"], report["orders"][::2],
                                      report["orders"][1::2], strict=True):
        qty = F(entry["quantity"])
        movement = qty * (closes[exit_order["createdTime"]] - closes[entry["createdTime"]])
        pair = {entry["clientOrderId"], exit_order["clientOrderId"]}
        fills = [f for f in report["fills"] if f["clientOrderId"] in pair]
        gross = sum(F(f["lastQty"]) * F(f["lastPx"]) * (1 if f["side"] == "sell" else -1)
                    for f in fills)
        fees = sum(F(f["commission"].split()[0]) for f in fills)
        net = gross - fees
        assert net == F(pos["realizedPnl"].split()[0]), entry["clientOrderId"]
        if net < worst:
            worst = net
            detail = (movement, gross - movement, fees, net)
        if net < -100:
            counts["loss_over_100"] += 1
    if worst < 0:
        for label, value in zip(("movement", "execution", "fees", "net"), detail):
            counts["worst_" + label] = str(Decimal(value.numerator) / value.denominator)
    return dict(sorted(counts.items()))


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Run without -O to enable assertions.")
    print(audit(Path(sys.argv[1]), json.loads(Path(sys.argv[2]).read_text(), parse_float=Decimal)))
