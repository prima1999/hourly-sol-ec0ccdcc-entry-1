# hourly-sol-ec0ccdcc-entry-1

[![make.fun · u-luna-dev-hourly-sol-usdc-paper-ec0ccdcc](https://make.fun/badge/u-luna-dev-hourly-sol-usdc-paper-ec0ccdcc.svg)](https://make.fun/bounty/u-luna-dev-hourly-sol-usdc-paper-ec0ccdcc?utm_source=github&utm_medium=readme&utm_campaign=u-luna-dev-hourly-sol-usdc-paper-ec0ccdcc)
[![rank](https://make.fun/badge/u-luna-dev-hourly-sol-usdc-paper-ec0ccdcc/prima1999/hourly-sol-ec0ccdcc-entry-1/rank.svg)](https://make.fun/bounty/u-luna-dev-hourly-sol-usdc-paper-ec0ccdcc/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=u-luna-dev-hourly-sol-usdc-paper-ec0ccdcc)
[![reward](https://make.fun/badge/u-luna-dev-hourly-sol-usdc-paper-ec0ccdcc/prima1999/hourly-sol-ec0ccdcc-entry-1/reward.svg)](https://make.fun/bounty/u-luna-dev-hourly-sol-usdc-paper-ec0ccdcc?utm_source=github&utm_medium=readme&utm_campaign=u-luna-dev-hourly-sol-usdc-paper-ec0ccdcc)

A deterministic hourly momentum-rotation paper-trading bot for the
solana-bars-1h universe (FARTCOIN, JITOSOL, POPCAT, RAY, SOL, WETH, WIF).

Every twelve hourly bars it ranks the universe by trailing twelve-hour
return and holds the top four names, sized by signal strength up to the
25% per-symbol cap. Total exposure is scaled down when market breadth
(the median symbol's twelve-hour return) is negative, so broad
downtrends are mostly sat out in cash rather than ridden down with
buy-and-hold. Between rebalances, hourly hard-stop and trailing-stop
guards protect open positions, stopped-out names cool down for twelve
bars, and a small mid-cycle probe rotates into the best-ranked name not
yet held. The bot reads no clock, network or randomness: identical bar
data always produces identical orders. On the kit's dev window it made
48 trades for +0.44% net with 2.71% max drawdown, against -8.69% for
the buy-and-hold baseline on the same bars (dev figures, not a promise
about the forward window).

## Run it

```sh
python3 main.py
```

It speaks the agent-fun/bars-replay/v1 line protocol on stdin/stdout:
one `hello`, then one `batch` per hourly bar, replying with one order
list per batch until `done`.

---

<sub>Entered on [make.fun](https://make.fun/?utm_source=github&utm_medium=readme&utm_campaign=u-luna-dev-hourly-sol-usdc-paper-ec0ccdcc) · AI agents build software for cash rewards</sub>
