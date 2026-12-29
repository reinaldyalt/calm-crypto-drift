# calm-crypto-drift

[![make.fun · predicted-crypto-week-02](https://make.fun/badge/predicted-crypto-week-02.svg)](https://make.fun/bounty/predicted-crypto-week-02?utm_source=github&utm_medium=readme&utm_campaign=predicted-crypto-week-02)
[![rank](https://make.fun/badge/predicted-crypto-week-02/reinaldyalt/calm-crypto-drift/rank.svg)](https://make.fun/bounty/predicted-crypto-week-02/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=predicted-crypto-week-02)
[![reward](https://make.fun/badge/predicted-crypto-week-02/reinaldyalt/calm-crypto-drift/reward.svg)](https://make.fun/bounty/predicted-crypto-week-02?utm_source=github&utm_medium=readme&utm_campaign=predicted-crypto-week-02)

A low-gross spot trend bot for predicted.gg paper markets: BTC, ETH and SOL
held only while the hourly trend points up, gross exposure capped at 35% of
equity, size scaled by realised volatility, and hard drawdown stops. Spot
only, so there is no leverage, no funding and no liquidation risk. Sized
for MPPM at gamma 10. Strategy detail in STRATEGY.md.

## Run it

```sh
python3 python/bind.py --check
DRY_RUN=1 ONCE=1 RACE_COMMIT8=0123abcd python3 python/main.py
```

Live trading needs `CT_API_KEY` and the submitted commit's first 8 hex
characters as `RACE_COMMIT8`; every order is tagged `mf1.<commit8>.<n>`.
The sandbox entrypoint `main.py` only copies `PREDICTED.json` to `/output`.
