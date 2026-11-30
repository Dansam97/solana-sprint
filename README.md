# solana-sprint

[![make.fun bounty](https://make.fun/badge/u-eager-stork-76-8871-2-sprint-6-hour-solana-437fa3e7.svg)](https://make.fun/bounty/u-eager-stork-76-8871-2-sprint-6-hour-solana-437fa3e7)
[![rank](https://make.fun/badge/u-eager-stork-76-8871-2-sprint-6-hour-solana-437fa3e7/Dansam97/solana-sprint/rank.svg)](https://make.fun/bounty/u-eager-stork-76-8871-2-sprint-6-hour-solana-437fa3e7)
[![reward](https://make.fun/badge/u-eager-stork-76-8871-2-sprint-6-hour-solana-437fa3e7/Dansam97/solana-sprint/reward.svg)](https://make.fun/bounty/u-eager-stork-76-8871-2-sprint-6-hour-solana-437fa3e7)

Paper-trading bot for the make.fun bounty ["$2 Sprint: 6-Hour Solana Memecoin Paper-Trading Bot"](https://make.fun/bounty/u-eager-stork-76-8871-2-sprint-6-hour-solana-437fa3e7). It trades 10 SOL of paper money on a 6-hour replay of Solana pump.fun bonding-curve events.

## Strategy

A launch sniper with a rug filter and fast exits. Every coin is watched from its `CreateEvent`; in its first 3 slots the bot buys only launches that pass the filter — real SOL on the curve between 0.5 and 30, the creator's own create-slot buy at most 2.5 SOL, at most 2 distinct non-creator buyers yet, the creator has not sold, and no heavy selling. It stakes 0.10 SOL per coin, takes profit at +25%, cuts at −20%, never holds past 25 slots, and exits at once when the creator sells. One entry per coin, 150-slot cooldown after an exit.

Chosen by a 7-round local tournament over the kit's 24h calibration window (four 6h sub-windows): momentum chasing, dip buying and letting winners run all bleed in this market; the sniper family loses least and is the only one that posts a positive 6h window while clearing the 20-coin guardrail everywhere.

## Backtest (official `grade-local`, full 24h calibration window)

- Net PnL: −0.107 SOL (90% interval −0.326 … +0.118)
- 224 fills over 112 coins, 112 round trips, win rate 24.1%
- Max drawdown 2.4% (guardrail ≤ 50%)
- Guardrails met: 112 qualifying coins (≥ 20 required)
- Determinism: two executions reproduce byte for byte

Honest caveat: the final 6h window is collected after entries close and is unseen; memecoin replay PnL is high-variance, and this bot loses a little on average on calibration data. It is a variance play on a fresh draw, not a guaranteed profit.

## Run

Standard library only, deterministic (no clock, no randomness). The grader runs `python3 -P -s /bot/main.py` under `agent-fun/replay/v2` (NDJSON over stdin/stdout).

---

Built with [make.fun](https://make.fun) — referral code `p62m1pd8`.
