"""Exercise partial entries and the settled-cash halt on isolated synthetic SIM paths. Run from repository root."""
import json
import subprocess
import tempfile
from decimal import Decimal as D
from pathlib import Path

root = Path.cwd()
cli = root / "src/Bytex.Cli/bin/Debug/net10.0/bytex.dll"
plugin = root / "retest-plugin"
config = root / "examples/community/martinsmark-retest/backtest.json"
instrument, = (root / "retest-data/instruments").glob("*.json")
epoch = 1735689600000000000
minute = 60_000_000_000


def setup():
    # One wider bar among the 24 ranges yields exactly 65.00875 USDT ATR.
    rows = [("49940", "49971.21", "49906.21", "49940", 100)] * 25
    rows[1] = ("49940", "49971.21", "49906", "49940", 100)
    rows.append(("49940", "50005", "49940", "50000", 130))
    rows.append(("49970", "49991.21", "49965", "49991.21", 80))
    return rows


def replay(rows):
    with tempfile.TemporaryDirectory() as tmp:
        def run(*args):
            p = subprocess.run(["dotnet", cli, *args], cwd=tmp, capture_output=True, text=True)
            if p.returncode:
                raise RuntimeError(p.stdout + p.stderr)

        folder = Path(tmp)
        (folder / "bars.csv").write_text("timestamp,open,high,low,close,volume\n" + "".join(
            str(epoch + i * minute) + "," + ",".join(map(str, row)) + "\n"
            for i, row in enumerate(rows, 1)))
        cfg = json.loads(config.read_text())
        feed, = cfg["data"]
        target = feed["catalogPath"]
        (folder / "backtest.json").write_text(json.dumps(cfg))
        run("catalog", "add-instrument", "--path", target, "--file", instrument)
        run("catalog", "import-csv", "-p", target, "-f", "bars.csv", "-k", "bars",
            "-i", json.loads(instrument.read_text())["id"], "--candle-series", feed["candleSeries"],
            "--timestamp-format", "unix_ns")
        run("--plugins", plugin, "backtest", "--config", "backtest.json")
        return json.loads((folder / "reports/quiet-retest/result.json").read_text(), parse_float=D)


def verify(price, expected_loss):
    rows = setup() + [("50900",) * 4 + (100,), ("50600",) * 4 + (100,)]
    rows += setup() + [(price,) * 4 + (100,)] + setup()
    rows.append(("49991.21",) * 4 + (100,))
    result = replay(rows)
    assert not result["faultedStrategies"]
    assert len(result["equityCurves"]["USDT"]) == 85
    # Independently calculate cash from expected executions, including both 10 bp fees.
    qty, entry, fee = D("0.4"), D("49991.21"), D("0.001")
    cost = qty * entry * (1 + fee)
    peak = D(100000) + qty * D(50600) * (1 - fee) - cost
    assert peak == D("100203.279516")
    loss = cost - qty * D(price) * (1 - fee)
    assert loss == D(expected_loss)
    cash = peak - loss
    assert cash > 99000  # A threshold measured from the initial balance would never fire.
    expected = [(27, "buy", entry), (29, "sell", D(50600)), (56, "buy", entry),
                (57, "sell", D(price))]
    if loss < 1000:
        expected.extend([(84, "buy", entry), (85, "sell", entry)])
        cash -= 2 * qty * entry * fee  # Shutdown flattens the last buy.
    orders, fills = result["orders"], result["fills"]
    assert len(orders) == len(fills) == len(expected), (price, len(orders), len(fills), len(expected))
    for order, fill, (index, side, px) in zip(orders, fills, expected):
        assert order["status"] == "filled" and order["clientOrderId"] == fill["clientOrderId"]
        assert order["createdTime"] == fill["eventTime"] == epoch + index * minute
        assert order["side"] == fill["side"] == side and D(fill["lastQty"]) == qty
        assert D(fill["lastPx"]) == px
        amount, code = fill["commission"].split()
        assert code == "USDT" and D(amount) == qty * px * fee
    summary, = [c for c in result["currencies"] if c["currency"] == "USDT"]
    assert summary["endingBalance"] == cash
    print(f"Exit {price}, peak-to-flat loss {loss:.6f}, entries {len(orders)//2}, final USDT {cash:.6f}")


def partial(path, bought):
    # 1 BTC candles limit fills to 0.1 BTC. Matching at each close precedes the strategy callback.
    rows = setup()
    rows[-1] = (*rows[-1][:4], 1)
    rows += [(p, p, p, p, 1) for p in path]
    result = replay(rows)
    assert not result["faultedStrategies"]
    buy, sell = result["orders"]
    qty = D("0.1") * bought
    assert D(buy["quantity"]) == D("0.4")
    assert buy["status"] == "canceled" and D(buy["filledQuantity"]) == qty, (path, buy)
    assert sell["status"] == "filled" and D(sell["quantity"]) == qty
    assert sell["createdTime"] == buy["tsLast"] == epoch + (26 + bought) * minute
    # The bar's liquidity is exhausted at cancellation. The exit starts on the next bar.
    cash = D(100000)
    prices = ["49991.21", *path][:2 * bought]
    assert len(result["fills"]) == len(prices) == 2 * bought
    for i, (price, fill) in enumerate(zip(prices, result["fills"])):
        side = "buy" if i < bought else "sell"
        assert fill["side"] == side and D(fill["lastQty"]) == D("0.1")
        assert fill["eventTime"] == epoch + (27 + i) * minute and D(fill["lastPx"]) == D(price)
        cash += D(price) * D("0.1") * (D("-1.001") if side == "buy" else D("0.999"))
    balances = {c["currency"]: c["endingBalance"] for c in result["currencies"]}
    assert balances["BTC"] == 0 and balances["USDT"] == cash
    print(f"First closes {path[:2]}, canceled {D('0.4') - qty} BTC, final USDT {cash:.8f}")


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Run without -O to enable assertions.")
    verify("47588.79", "1000")
    verify("47588.80", "999.996004")
    verify("47588.78", "1000.003996")

    # Initial threshold 49971.21 - 2 * 65.00875 = 49841.1925.
    tail = [49600, 49300, 49100, 49000, 48900, 48800, 48700, 48600]
    partial([49700, *tail], 2)
    partial(["49841.19", *tail], 2)
    partial(["49841.20", *tail], 3)
    # Peak 50200 raises the threshold to 50004.97375 while the buy is still pending.
    partial([50200, 50000, *tail], 3)
