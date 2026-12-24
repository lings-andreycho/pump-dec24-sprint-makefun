# pump-dec24-sprint-makefun

[![make.fun · u-bryanphan-pump-fun-6h-paper-sprint-dec-24-476f775b](https://make.fun/badge/u-bryanphan-pump-fun-6h-paper-sprint-dec-24-476f775b.svg)](https://make.fun/bounty/u-bryanphan-pump-fun-6h-paper-sprint-dec-24-476f775b?utm_source=github&utm_medium=readme&utm_campaign=u-bryanphan-pump-fun-6h-paper-sprint-dec-24-476f775b) [![rank](https://make.fun/badge/u-bryanphan-pump-fun-6h-paper-sprint-dec-24-476f775b/lings-andreycho/pump-dec24-sprint-makefun/rank.svg)](https://make.fun/bounty/u-bryanphan-pump-fun-6h-paper-sprint-dec-24-476f775b/leaderboard) [![reward](https://make.fun/badge/u-bryanphan-pump-fun-6h-paper-sprint-dec-24-476f775b/lings-andreycho/pump-dec24-sprint-makefun/reward.svg)](https://make.fun/bounty/u-bryanphan-pump-fun-6h-paper-sprint-dec-24-476f775b)

Entry for the make.fun bounty [Pump.fun 6H Paper Sprint (Dec 24 Alpha): Free Entry, Top 10 Paid](https://make.fun/bounty/u-bryanphan-pump-fun-6h-paper-sprint-dec-24-476f775b).

## Strategy

Deterministic paper-trading bot for the `pumpfun-replay` template (`pumpfun-forward-6h`, ranked by `net_pnl`). It only buys coins that already hold at least 2 SOL of real reserve, have at least 5 distinct buyers, buy volume at least 1.5x sell volume, and a price 1.25x-4.0x its first mark. Candidates are ranked by rise tempered by buyer breadth. Clips are 0.35 SOL, at most 8 positions, one shot per mint. Exits: take-profit at 1.60x, stop-loss at 0.75x, trailing exit 20% below the peak, a 6000-slot time stop, or curve completion.

Both field naming generations are accepted (`*_sol_reserves`/`sol_amount` and `*_quote_reserves`/`quote_amount`), so marks-only updates are never invisible.

## Run

```bash
python3 main.py
```

Reads the replay protocol as JSON lines on stdin (`hello`, `batch`, `done`) and writes `reply` JSON lines with orders on stdout. Stdlib only, no network, no randomness.

## License

MIT
